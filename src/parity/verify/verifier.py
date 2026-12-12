"""Orchestrate verification: legacy outputs vs dbt outputs on every seed set.

The status of each procedure is computed from evidence (`compute_status`) and checked again by
`VerificationResult`, so nothing upstream, including the agent, can choose it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, model_validator

from parity.analyze import ProcedureAnalysis, analyze_directory
from parity.models import DiffResult, Status, compute_status
from parity.verify.diff import CompareRules, TableData, diff_table
from parity.verify.legacy_runner import LegacyRunner
from parity.verify.mssql import MssqlSettings
from parity.verify.schema import Table, parse_schema
from parity.verify.seeds import SeedSet, generate_seed_sets, harvest_literals, load_sql_seed
from parity.verify.target_runner import TargetRunner

# seed set label -> procedure -> output table -> rows
LegacyOutputs = dict[str, dict[str, dict[str, TableData]]]


@dataclass(frozen=True)
class LegacyProject:
    """A legacy folder: `schema.sql`, `procedures/*.sql`, optional `sample_seed.sql`."""

    root: Path
    schema_sql: str
    tables: dict[str, Table]
    analyses: list[ProcedureAnalysis]
    procedure_sql: dict[str, str]  # procedure name -> file text
    literals: dict[str, int]
    sample_seed_sql: str | None = field(default=None, repr=False)

    @property
    def input_tables(self) -> list[Table]:
        """Tables any procedure reads, in schema order (plus all `dbo` sources, since dynamic
        SQL can read tables that static analysis cannot see)."""
        wanted = {t for a in self.analyses for t in a.inputs}
        return [t for name, t in self.tables.items() if name in wanted or t.schema == "dbo"]


def load_legacy_project(root: Path) -> LegacyProject:
    root = Path(root)
    analyses = [a for a in analyze_directory(root) if a.name]
    texts = {a.name: (root / a.path).read_text() for a in analyses if a.name}
    sample = root / "sample_seed.sql"
    return LegacyProject(
        root=root,
        schema_sql=(root / "schema.sql").read_text(),
        tables=parse_schema((root / "schema.sql").read_text()),
        analyses=analyses,
        procedure_sql=texts,  # type: ignore[arg-type]
        literals=harvest_literals(texts.values()),
        sample_seed_sql=sample.read_text() if sample.is_file() else None,
    )


def default_seed_sets(project: LegacyProject, seed: int = 0) -> list[SeedSet]:
    """`sample` (when the folder has one) followed by the generated family."""
    inputs = project.input_tables
    sets = generate_seed_sets(inputs, project.literals, seed=seed)
    if project.sample_seed_sql is not None:
        sets.insert(0, load_sql_seed(project.sample_seed_sql, inputs))
    return sets


def verification_seed_sets(project: LegacyProject, seeds: Sequence[int] = (0, 1)) -> list[SeedSet]:
    """`sample` plus one generated family per seed number. Bugs that show only on exact half
    cents or ties at the top of a ranking are caught on most seed numbers but not all, so a
    VERIFIED claim rests on more than one."""
    if not seeds:
        raise ValueError("at least one seed number is needed")
    first, *rest = seeds
    sets = default_seed_sets(project, seed=first)
    for n in rest:
        sets += [s for s in default_seed_sets(project, seed=n) if s.name != "sample"]
    return sets


def model_name(output_table: str) -> str:
    """The dbt model that replaces legacy output table `schema.name`."""
    return output_table.split(".")[-1]


def run_legacy(
    settings: MssqlSettings,
    project: LegacyProject,
    seeds: Sequence[SeedSet],
    procedures: Sequence[ProcedureAnalysis] | None = None,
) -> LegacyOutputs:
    """Run each procedure on each seed set in one scratch SQL Server database."""
    analyses = list(procedures or project.analyses)
    out: LegacyOutputs = {}
    with LegacyRunner(settings, project.schema_sql, project.tables) as runner:
        for a in analyses:
            runner.install(project.procedure_sql[a.name])  # type: ignore[index]
        for seed in seeds:
            runner.load(seed)
            dirty: set[str] = set()
            per_seed: dict[str, dict[str, TableData]] = {}
            for a in analyses:
                stale = [t for t in a.inputs if t in dirty]
                if stale:  # an earlier procedure wrote a table this one reads
                    runner.load(seed, only=stale)
                per_seed[a.name] = runner.run(a.name, a.outputs)  # type: ignore[arg-type]
                dirty |= set(a.outputs)
            out[seed.label] = per_seed
    return out


class VerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    procedure: str
    models: list[str]
    built: bool
    tests_passed: bool
    diffs: list[DiffResult]
    status: Status
    errors: list[str] = []

    @model_validator(mode="after")
    def _status_is_computed(self) -> Self:
        expected = compute_status(
            built=self.built, tests_passed=self.tests_passed, diffs=self.diffs
        )
        if self.status != expected:
            raise ValueError(f"status {self.status} does not follow from the evidence ({expected})")
        return self


@dataclass
class _Progress:
    built: bool = True
    tests_passed: bool = True
    diffs: list[DiffResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return not (self.built and self.tests_passed and all(d.clean for d in self.diffs))


def verify_project(
    project: LegacyProject,
    analyses: Sequence[ProcedureAnalysis],
    legacy_outputs: LegacyOutputs,
    project_dir: Path,
    seeds: Sequence[SeedSet],
    *,
    work_dir: Path,
    rules: CompareRules | None = None,
    stop_on_failure: bool = False,
    runner: Any = None,
) -> list[VerificationResult]:
    """Verify each procedure's dbt models against its legacy outputs on every seed set.

    One dbt run per seed set covers all the procedures' models. With `stop_on_failure`, a
    procedure stops at its first failing seed set (enough to prove it is not VERIFIED).
    `runner` defaults to the local DuckDB TargetRunner; anything with the same `run(seed,
    models) -> TargetResult` works (the Databricks runner)."""
    rules = rules or CompareRules()
    runner = runner or TargetRunner(project_dir, project.tables, work_dir)
    models = {a.name: [model_name(t) for t in a.outputs] for a in analyses}
    progress = {a.name: _Progress() for a in analyses}
    for seed in seeds:
        active = [a for a in analyses if not (stop_on_failure and progress[a.name].failed)]
        if not active:
            break
        selected = sorted({m for a in active for m in models[a.name]})
        target = runner.run(seed, selected)
        for a in active:
            p = progress[a.name]
            mine = models[a.name]
            if not all(m in target.outputs for m in mine):
                p.built = False
                p.errors += [f"{seed.label}: {msg}" for msg in target.messages]
            failing = [t for m in mine for t in target.failed_tests.get(m, [])]
            if failing:
                p.tests_passed = False
                p.errors += [f"{seed.label}: dbt test failed: {t}" for t in failing]
            legacy = legacy_outputs[seed.label][a.name]  # type: ignore[index]
            for table in a.outputs:
                p.diffs.append(
                    diff_table(
                        legacy[table],
                        target.outputs.get(model_name(table)),
                        seed_set=seed.label,
                        table=table,
                        key=list(project.tables[table].primary_key),
                        rules=rules,
                    )
                )
    results = []
    for a in analyses:
        p = progress[a.name]
        status = compute_status(built=p.built, tests_passed=p.tests_passed, diffs=p.diffs)
        results.append(
            VerificationResult(
                procedure=a.name or a.path,
                models=models[a.name],
                built=p.built,
                tests_passed=p.tests_passed,
                diffs=p.diffs,
                status=status,
                errors=p.errors,
            )
        )
    return results
