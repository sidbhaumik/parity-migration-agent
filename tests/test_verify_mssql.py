"""The harness end to end: SQL Server vs the reference dbt project on every seed set.

Run with: uv run pytest -q -m mssql (skips when the container is down).
"""

import pytest

from parity.models import DiffResult
from parity.verify import (
    CompareRules,
    LegacyOutputs,
    LegacyProject,
    SeedSet,
    TableData,
    VerificationResult,
    diff_table,
    verify_project,
)
from tests.fixture_expected import EXPECTED, REFERENCE_DIR, REFERENCE_MODELS

pytestmark = pytest.mark.mssql


def test_seed_family(seed_sets: list[SeedSet]) -> None:
    generated = [
        "typical", "nulls", "duplicates", "empty", "boundary_dates",
        "extreme_numbers", "half_cents", "unicode", "trailing_spaces",
    ]  # fmt: skip
    assert [s.label for s in seed_sets] == [
        "sample:0",
        *(f"{n}:0" for n in generated),
        *(f"{n}:1" for n in generated),
    ]


def test_every_procedure_runs_on_every_seed_set(
    legacy_outputs: LegacyOutputs, legacy_project: LegacyProject, seed_sets: list[SeedSet]
) -> None:
    procs = {a.name for a in legacy_project.analyses}
    assert len(procs) == 8
    for s in seed_sets:
        assert set(legacy_outputs[s.label]) == procs, s.label


def test_legacy_sample_matches_hand_computed_rows(legacy_outputs: LegacyOutputs) -> None:
    for proc, (table, columns, expected) in EXPECTED.items():
        actual = legacy_outputs["sample:0"][f"dbo.{proc}"][f"rpt.{table}"]
        d = diff_table(
            TableData(columns=columns, rows=tuple(expected)),
            actual,
            seed_set="sample",
            table=table,
            key=[],
            rules=CompareRules(),
        )
        assert d.clean, (proc, d.sample)


def test_generated_sets_exercise_every_procedure(legacy_outputs: LegacyOutputs) -> None:
    for proc, outputs in legacy_outputs["typical:0"].items():
        assert any(t.rows for t in outputs.values()), f"typical seed gives {proc} no rows"


@pytest.fixture(scope="module")
def reference_results(
    legacy_project: LegacyProject,
    legacy_outputs: LegacyOutputs,
    seed_sets: list[SeedSet],
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, VerificationResult]:
    analyses = [a for a in legacy_project.analyses if a.name != "dbo.usp_dynamic_region_report"]
    results = verify_project(
        legacy_project,
        analyses,
        legacy_outputs,
        REFERENCE_DIR,
        seed_sets,
        work_dir=tmp_path_factory.mktemp("reference"),
    )
    return {r.procedure: r for r in results}


@pytest.mark.parametrize("proc", sorted(REFERENCE_MODELS))
def test_reference_is_verified_on_every_seed_set(
    reference_results: dict[str, VerificationResult], seed_sets: list[SeedSet], proc: str
) -> None:
    r = reference_results[f"dbo.{proc}"]
    bad = [(d.seed_set, d.table, d.sample[:2], d.schema_mismatches) for d in r.diffs if not d.clean]
    assert r.status == "VERIFIED", (r.errors, bad)
    assert r.built and r.tests_passed
    assert {d.seed_set for d in r.diffs} == {s.label for s in seed_sets}
    assert r.models == [REFERENCE_MODELS[proc]]
    assert all(d.rules for d in r.diffs)


def test_status_is_computed_not_chosen() -> None:
    dirty = DiffResult(
        seed_set="typical", table="t", legacy_rows=1, target_rows=1, mismatched_rows=1, clean=False
    )
    with pytest.raises(ValueError):
        VerificationResult(
            procedure="dbo.p", models=["t"], built=True, tests_passed=True, diffs=[dirty],
            status="VERIFIED",
        )  # fmt: skip
