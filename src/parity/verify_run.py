"""`parity verify`: re-verify a dbt models folder against the legacy procedures. No model calls.

Takes any folder with `models/` (a finished `parity migrate` run, or models people maintain
by hand), builds them in a fresh scratch dbt project on DuckDB and diffs every in-scope
procedure's outputs against SQL Server on the verification seed sets. Used by the CLI, the
MCP server and the GitHub Action; the status of each procedure is computed by the verifier.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from parity import __version__
from parity.migrate import LegacyFn, declared_rules, out_of_scope_reason, select_procedures
from parity.report.markdown import md, table
from parity.tools.guard import GuardError, check_model_content, check_yml_content
from parity.tools.project import scaffold
from parity.verify import load_legacy_project, verification_seed_sets, verify_project
from parity.verify.diff import CompareRules
from parity.verify.verifier import VerificationResult

REPORT_JSON = "verification.json"
REPORT_MD = "verification.md"
FAIL_ON = frozenset({"mismatch", "needs_human"})

Log = Callable[[str], None]


class VerifyReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parity_version: str
    legacy: str  # folder name of the legacy project
    models: str  # folder that was verified
    started_at: str
    wall_seconds: float
    seed_sets: list[str]
    comparison_rules: list[str]
    out_of_scope: dict[str, str]  # procedure -> why it is not verified
    no_models: dict[str, list[str]]  # procedure -> models it needs that the folder lacks
    results: list[VerificationResult]

    def counts(self) -> dict[str, int]:
        out = {"VERIFIED": 0, "MISMATCH": 0, "NEEDS_HUMAN": 0}
        for r in self.results:
            out[r.status] += 1
        return out

    def failed(self, fail_on: Iterable[str]) -> list[str]:
        """Procedures whose status is in `fail_on` (lower-case: mismatch, needs_human)."""
        wanted = {f.upper() for f in fail_on}
        return [r.procedure for r in self.results if r.status in wanted]


def parse_fail_on(value: str) -> frozenset[str]:
    items = frozenset(x.strip().lower() for x in value.split(",") if x.strip())
    if not items or not items <= FAIL_ON:
        raise ValueError(f"fail-on must be a comma list of: {', '.join(sorted(FAIL_ON))}")
    return items


def check_models(models_dir: Path) -> dict[str, str]:
    """Every .sql and .yml under `models_dir` through the agent's write guard: models from a
    pull request get the same limits as models from the agent. Returns path -> error."""
    errors: dict[str, str] = {}
    for p in sorted(models_dir.rglob("*")):
        rel = p.relative_to(models_dir).as_posix()
        if p.is_symlink():
            errors[rel] = "symlinks are not allowed in models/"
        elif not p.is_file() or rel == "sources.yml":
            continue
        elif p.suffix not in (".sql", ".yml"):
            errors[rel] = "only .sql and .yml files are allowed in models/"
        else:
            try:
                text = p.read_text()
                check_yml_content(text) if p.suffix == ".yml" else check_model_content(text, rel)
            except (GuardError, UnicodeDecodeError) as exc:
                errors[rel] = str(exc)
    return errors


def _stage(models_dir: Path, work: Path, input_tables: Sequence) -> Path:  # type: ignore[type-arg]
    """A fresh dbt project under `work` holding a copy of the models. `sources.yml` and the
    project files are generated from the legacy DDL, never taken from the folder."""
    if work.exists():
        shutil.rmtree(work)
    target = scaffold(work, input_tables)
    for p in models_dir.rglob("*"):
        rel = p.relative_to(models_dir)
        if p.is_file() and rel.as_posix() != "sources.yml":
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, target / rel)
    return work


def verify_models(
    project_dir: Path,
    legacy_dir: Path,
    *,
    seeds: Sequence[int] = (0, 1),
    only: Sequence[str] = (),
    quick: bool = False,
    legacy_fn: LegacyFn | None = None,
    log: Log = lambda _: None,
) -> VerifyReport:
    """Verify `project_dir/models` against `legacy_dir`. Raises ValueError for bad input
    (no models folder, models the guard refuses, unknown procedures)."""
    started = datetime.now(UTC).isoformat(timespec="seconds")
    clock = time.monotonic()
    project_dir = Path(project_dir)
    models_dir = project_dir / "models"
    if not models_dir.is_dir():
        raise ValueError(f"{project_dir} has no models/ folder")
    refused = check_models(models_dir)
    if refused:
        detail = "; ".join(f"{k}: {v}" for k, v in list(refused.items())[:5])
        raise ValueError(f"{len(refused)} model files are not allowed: {detail}")

    project = load_legacy_project(legacy_dir)
    procedures = select_procedures(project.analyses, list(only))
    out_of_scope = {a.name: r for a in procedures if (r := out_of_scope_reason(a))}
    have = {p.stem for p in models_dir.rglob("*.sql")}
    no_models: dict[str, list[str]] = {}
    to_verify = []
    for a in procedures:
        if a.name in out_of_scope:
            continue
        missing = sorted(set(project.models_for(a).values()) - have)
        if missing:
            no_models[a.name] = missing  # type: ignore[index]
        else:
            to_verify.append(a)

    seed_sets = verification_seed_sets(project, seeds)
    if quick:
        seed_sets = [s for s in seed_sets if s.name in {"sample", "typical", "unicode"}][:3]
    log(f"{len(to_verify)} procedures to verify on {len(seed_sets)} seed sets; "
        f"{len(no_models)} without models, {len(out_of_scope)} out of scope")  # fmt: skip

    results: list[VerificationResult] = []
    if to_verify:
        if legacy_fn is None:
            from parity.migrate import legacy_from_mssql

            legacy_fn = legacy_from_mssql
        log("Running the legacy procedures on SQL Server...")
        legacy = legacy_fn(project, seed_sets, to_verify)
        work = project_dir / ".parity" / "verify"
        dbt_project = _stage(models_dir, work / "project", project.input_tables)
        # A previous run's DuckDB files would collide with this run's names.
        shutil.rmtree(work / "run", ignore_errors=True)
        log("Building the models on DuckDB and diffing...")
        results = verify_project(
            project, to_verify, legacy, dbt_project, seed_sets, work_dir=work / "run"
        )

    return VerifyReport(
        parity_version=__version__,
        legacy=Path(legacy_dir).resolve().name,
        models=project_dir.resolve().name,
        started_at=started,
        wall_seconds=round(time.monotonic() - clock, 1),
        seed_sets=[s.label for s in seed_sets],
        comparison_rules=CompareRules().describe() + declared_rules(project),
        out_of_scope=out_of_scope,  # type: ignore[arg-type]
        no_models=no_models,
        results=results,
    )


def render_verify_markdown(r: VerifyReport) -> str:
    c = r.counts()
    lines = [
        "# Parity verification",
        "",
        f"Models in `{md(r.models)}` against legacy project `{md(r.legacy)}`: "
        f"{len(r.seed_sets)} seed sets, {r.wall_seconds:.0f} s. Legacy procedures ran on SQL "
        "Server, models on DuckDB; no model call.",
        "",
        f"**{c['VERIFIED']} VERIFIED, {c['MISMATCH']} MISMATCH, {c['NEEDS_HUMAN']} NEEDS_HUMAN.**",
        "",
    ]
    rows = [
        [md(x.procedure), x.status, f"{sum(d.clean for d in x.diffs)}/{len(x.diffs)} clean diffs"]
        for x in r.results
    ]
    rows += [[md(p), "no models", md("needs " + ", ".join(m))] for p, m in r.no_models.items()]
    rows += [[md(p), "out of scope", md(why)] for p, why in r.out_of_scope.items()]
    lines += table(["Procedure", "Status", "Detail"], rows) + [""]
    for x in r.results:
        if x.status != "VERIFIED":
            lines += [f"## {md(x.procedure)}: {x.status}", ""]
            lines += [f"- {md(e)}" for e in x.errors[:8]]
            bad = [d for d in x.diffs if not d.clean][:3]
            lines += [
                f"- {md(d.seed_set)} {md(d.table)}: {d.mismatched_rows} rows differ "
                f"(legacy {d.legacy_rows}, dbt {d.target_rows})"
                for d in bad
            ]
            lines.append("")
    lines += ["## Comparison rules", ""] + [f"- {md(x)}" for x in r.comparison_rules]
    return "\n".join(lines) + "\n"


def write_verify_reports(r: VerifyReport, out_dir: Path) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    j, m = out_dir / REPORT_JSON, out_dir / REPORT_MD
    j.write_text(r.model_dump_json(indent=2))
    m.write_text(render_verify_markdown(r))
    return j, m
