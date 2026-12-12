"""`parity verify-target databricks`: re-verify a finished run's models on Databricks.

Takes the procedures a run left VERIFIED on DuckDB, ports their models (no model call), and
verifies them in scratch schemas created for this run and always dropped at the end.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from parity import __version__
from parity.report.markdown import md, table
from parity.report.writer import JSON_FILE, load_report
from parity.verify import (
    LegacyOutputs,
    LegacyProject,
    SeedSet,
    load_legacy_project,
    verification_seed_sets,
    verify_project,
)
from parity.verify.databricks import (
    DatabricksRunner,
    DatabricksSettings,
    ScratchSchemas,
    Warehouse,
    connect_settings,
    port_project,
)
from parity.verify.diff import CompareRules
from parity.verify.verifier import VerificationResult

REPORT_JSON = "databricks_verification.json"
REPORT_MD = "databricks_verification.md"
_REF = re.compile(r"ref\(\s*['\"]([A-Za-z0-9_]+)['\"]\s*\)")

Log = Callable[[str], None]
LegacyFn = Callable[[LegacyProject, list[SeedSet], list[Any]], LegacyOutputs]


class TargetReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parity_version: str
    target: str = "databricks"
    source_run: str  # folder name of the run that was re-verified
    source_prompt_sha256: str
    catalog: str
    started_at: str
    wall_seconds: float
    seed_sets: list[str]
    comparison_rules: list[str]
    models_ported: list[str]
    port_errors: dict[str, str]  # model path -> why it could not be ported
    not_portable: dict[str, list[str]]  # procedure -> models it needs that did not port
    skipped: dict[str, str]  # procedure -> why it was not re-verified
    results: list[VerificationResult]
    schemas_created: list[str]
    schemas_left: list[str]  # not dropped (should be empty)

    def counts(self) -> dict[str, int]:
        out = {"VERIFIED": 0, "MISMATCH": 0, "NEEDS_HUMAN": 0, "NOT_PORTABLE": 0}
        for r in self.results:
            out[r.status] += 1
        out["NOT_PORTABLE"] = len(self.not_portable)
        return out


def _needs(models_dir: Path, model: str) -> set[str]:
    """`model` and every model it refs, transitively, by name."""
    by_name = {p.stem: p for p in models_dir.rglob("*.sql")}
    seen: set[str] = set()
    todo = [model]
    while todo:
        name = todo.pop()
        if name in seen or name not in by_name:
            seen.add(name)
            continue
        seen.add(name)
        todo += _REF.findall(by_name[name].read_text())
    return seen


def verify_on_databricks(
    run_dir: Path,
    legacy_dir: Path,
    settings: DatabricksSettings,
    *,
    seeds: Sequence[int] = (0, 1),
    quick: bool = False,
    legacy_fn: LegacyFn | None = None,
    warehouse_factory: Callable[[], Warehouse] | None = None,
    dbt: Callable[[list[str]], Any] | None = None,
    log: Log = lambda _: None,
) -> TargetReport:
    started = datetime.now(UTC).isoformat(timespec="seconds")
    clock = time.monotonic()
    run_dir = Path(run_dir)
    run = load_report(run_dir / JSON_FILE)
    models_dir = run_dir / "models"
    project = load_legacy_project(legacy_dir)
    by_name = {a.name: a for a in project.analyses}
    skipped = {
        p.migration.procedure: f"{p.migration.status} on DuckDB"
        for p in run.procedures
        if p.migration.status != "VERIFIED"
    }
    candidates = [
        by_name[p.migration.procedure]
        for p in run.procedures
        if p.migration.status == "VERIFIED" and p.migration.procedure in by_name
    ]

    seed_sets = verification_seed_sets(project, seeds)
    if quick:
        seed_sets = [s for s in seed_sets if s.name in {"sample", "typical", "unicode"}][:3]
    schemas = ScratchSchemas.new([t.schema for t in project.input_tables])
    work = run_dir / ".parity" / "databricks"
    project_dir = work / "project"
    port = port_project(models_dir, project_dir, settings.catalog, schemas, project.input_tables)
    failed = {Path(p).stem for p in port.errors}
    not_portable: dict[str, list[str]] = {}
    for a in candidates:
        outputs = project.models_for(a).values()
        missing = sorted({m for o in outputs for m in _needs(models_dir, o)} & failed)
        if missing:
            not_portable[a.name] = missing  # type: ignore[index]
    # Drop ported models that ref an unportable one, so dbt can compile the rest.
    for rel in list(port.written):
        if _needs(models_dir, Path(rel).stem) & failed:
            (project_dir / "models" / rel).unlink()
            port.written.remove(rel)
    to_verify = [a for a in candidates if a.name not in not_portable]
    log(
        f"Ported {len(port.written)} models; {len(port.errors)} could not be ported; "
        f"{len(to_verify)} procedures to verify on {len(seed_sets)} seed sets"
    )

    results: list[VerificationResult] = []
    created: list[str] = []
    left: list[str] = []
    if to_verify:
        if legacy_fn is None:
            from parity.migrate import legacy_from_mssql

            legacy_fn = legacy_from_mssql
        log("Running the legacy procedures on SQL Server...")
        legacy = legacy_fn(project, seed_sets, to_verify)
        conn = None if warehouse_factory else connect_settings(settings)
        wh = warehouse_factory() if warehouse_factory else Warehouse(conn, settings.catalog)  # type: ignore[arg-type]
        with wh:
            try:
                for name in schemas.all:
                    wh.create_schema(name)
                log(f"Created scratch schemas {', '.join(schemas.all)} in {settings.catalog}")
                runner = DatabricksRunner(
                    project_dir,
                    project.tables,
                    work,
                    wh,
                    schemas,
                    project.input_tables,
                    dbt=dbt,
                    log=log,
                )
                results = verify_project(
                    project, to_verify, legacy, project_dir, seed_sets, work_dir=work, runner=runner
                )
            finally:
                created = list(wh.created)
                left = wh.drop_created()
                log(
                    "Dropped the scratch schemas"
                    if not left
                    else f"COULD NOT DROP: {', '.join(left)}"
                )

    return TargetReport(
        parity_version=__version__,
        source_run=run_dir.name,
        source_prompt_sha256=run.prompt_sha256,
        catalog=settings.catalog,
        started_at=started,
        wall_seconds=round(time.monotonic() - clock, 1),
        seed_sets=[s.label for s in seed_sets],
        comparison_rules=CompareRules().describe(),
        models_ported=port.written,
        port_errors=port.errors,
        not_portable=not_portable,
        skipped=skipped,
        results=results,
        schemas_created=created,
        schemas_left=left,
    )


def render_target_markdown(r: TargetReport) -> str:
    c = r.counts()
    lines = [
        "# Databricks verification",
        "",
        f"Re-verification of run `{md(r.source_run)}` (prompt `{md(r.source_prompt_sha256)}`) "
        f"on Databricks, catalog `{md(r.catalog)}`, {len(r.seed_sets)} seed sets, "
        f"{r.wall_seconds:.0f} s. Models were translated from DuckDB SQL with sqlglot; no "
        "model call.",
        "",
        f"**{c['VERIFIED']} VERIFIED, {c['MISMATCH']} MISMATCH, {c['NEEDS_HUMAN']} NEEDS_HUMAN, "
        f"{c['NOT_PORTABLE']} NOT_PORTABLE.**",
        "",
    ]
    rows = [
        [md(x.procedure), x.status, f"{sum(d.clean for d in x.diffs)}/{len(x.diffs)} clean diffs"]
        for x in r.results
    ]
    rows += [
        [md(p), "NOT_PORTABLE", md("needs " + ", ".join(m))] for p, m in r.not_portable.items()
    ]
    rows += [[md(p), "skipped", md(why)] for p, why in r.skipped.items()]
    lines += table(["Procedure", "Status", "Detail"], rows) + [""]
    if r.port_errors:
        lines += ["## Models that could not be ported", ""]
        lines += table(["Model", "Reason"], [[md(k), md(v)] for k, v in r.port_errors.items()])
        lines.append("")
    for x in r.results:
        if x.status != "VERIFIED":
            lines += [f"## {md(x.procedure)}: {x.status}", ""]
            lines += [f"- {md(e)}" for e in x.errors[:8]]
            bad = [d for d in x.diffs if not d.clean][:3]
            lines += [
                f"- {md(d.seed_set)} {md(d.table)}: {d.mismatched_rows} rows differ "
                f"(legacy {d.legacy_rows}, Databricks {d.target_rows})"
                for d in bad
            ]
            lines.append("")
    lines += ["## Comparison rules", ""] + [f"- {md(x)}" for x in r.comparison_rules] + [""]
    lines.append(
        f"Scratch schemas created: {len(r.schemas_created)}, left behind: {len(r.schemas_left)}."
    )
    return "\n".join(lines) + "\n"


def write_target_reports(r: TargetReport, run_dir: Path) -> tuple[Path, Path]:
    j, m = Path(run_dir) / REPORT_JSON, Path(run_dir) / REPORT_MD
    j.write_text(r.model_dump_json(indent=2))
    m.write_text(render_target_markdown(r))
    return j, m
