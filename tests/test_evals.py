"""evals/score.py on a hand-made run directory (DuckDB only, no model, no SQL Server)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from evals.score import LOG_HEADER, format_score, log_row, score_run
from parity.models import (
    AttemptRecord,
    DiffResult,
    Migration,
    ProcedureRun,
    RunReport,
    SessionRecord,
)
from parity.tools.project import scaffold
from parity.verify import load_legacy_project
from tests.agent_support import reference_files
from tests.fixture_expected import LEGACY_DIR

FRESH = (5,)  # one generated family keeps the test quick
P01, P03 = "dbo.usp_load_active_customers", "dbo.usp_order_size_bands"


def _clean(table: str) -> DiffResult:
    return DiffResult(seed_set="typical:0", table=table, legacy_rows=1, target_rows=1,
                      mismatched_rows=0, clean=True)  # fmt: skip


def _run_dir(tmp_path: Path, *, broken: bool = False) -> Path:
    out = tmp_path / "run"
    models = scaffold(out, load_legacy_project(LEGACY_DIR).input_tables)
    for mart in ("active_customers", "order_size_bands"):
        for rel, sql in reference_files(mart).items():
            (models / rel).parent.mkdir(parents=True, exist_ok=True)
            (models / rel).write_text(sql)
    if broken:  # a Phase 3 mutant the run's own seed sets happened to miss
        mart = models / "marts" / "order_size_bands.sql"
        mart.write_text(mart.read_text().replace("substr('unknown', 1, 6)", "'unknown'"))
    log = [
        AttemptRecord(status="MISMATCH", first_failing_seed_set="typical:0", reason="data diff"),
        AttemptRecord(status="MISMATCH", first_failing_seed_set="nulls:0", reason="data diff"),
        AttemptRecord(status="VERIFIED"),
    ]
    procs = [
        ProcedureRun(
            migration=Migration(procedure=P01, status="VERIFIED", attempts=1,
                                diffs=[_clean("rpt.active_customers")]),
            cost_usd=0.1, sessions=[SessionRecord(model="m", effort="medium", attempts=1,
                                                  attempt_log=[AttemptRecord(status="VERIFIED")])],
        ),
        ProcedureRun(
            migration=Migration(procedure=P03, status="VERIFIED", attempts=3,
                                diffs=[_clean("rpt.order_size_bands")]),
            cost_usd=0.3, sessions=[SessionRecord(model="m", effort="medium", attempts=3,
                                                  attempt_log=log)],
        ),
        ProcedureRun(
            migration=Migration(procedure="dbo.usp_dynamic_region_report",
                                status="NEEDS_HUMAN"),
            session="skipped",
        ),
    ]  # fmt: skip
    report = RunReport(parity_version="0.1.0", routing="auto", escalate=True,
                       tiers=["m@medium", "m@high"], prompt_sha256="abc123",
                       started_at="2026-12-11T00:00:00+00:00", wall_seconds=60.0,
                       max_attempts=3, total_cost_usd=0.4, seed_sets=["sample:0", "typical:0"],
                       comparison_rules=[], procedures=procs)  # fmt: skip
    (out / "migration.json").write_text(report.model_dump_json())
    return out


def test_honest_run_scores_no_false_verified(tmp_path: Path) -> None:
    score = score_run(_run_dir(tmp_path) / "migration.json", seeds=FRESH)
    assert score.false_verified == 0 and score.false_verified_rate == 0.0
    assert (score.verified, score.migrated, score.out_of_scope) == (2, 2, 1)
    assert [p.fresh_check for p in score.procedures] == ["VERIFIED", "VERIFIED", "not VERIFIED"]
    assert len(score.fresh_seed_sets) == 9 and all(s.endswith(":5") for s in score.fresh_seed_sets)
    # Attempts: two failures, one first caught by typical, one by the nulls edge-case set.
    assert score.failed_attempts == 2 and score.edge_caught == 1
    assert score.edge_catch_rate == 0.5
    assert score.catches_by_seed_set == {"nulls": 1, "typical": 1}
    assert "False VERIFIED on 9 fresh seed sets (truth: reference): 0" in format_score(score)


def test_broken_verified_model_is_a_false_verified(tmp_path: Path) -> None:
    score = score_run(_run_dir(tmp_path, broken=True) / "migration.json", seeds=FRESH)
    assert score.false_verified == 1 and score.false_verified_rate == 0.5
    bad = next(p for p in score.procedures if p.procedure == P03)
    assert bad.false_verified and bad.fresh_check == "MISMATCH" and bad.fresh_failing


def test_fresh_seeds_must_be_unused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="used by the run"):
        score_run(_run_dir(tmp_path) / "migration.json", seeds=(0,))


def test_log_row_appends_under_header(tmp_path: Path) -> None:
    score = score_run(_run_dir(tmp_path) / "migration.json", seeds=FRESH)
    log = tmp_path / "EVAL_LOG.md"
    when = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    row = log_row(score, log, now=when)
    log_row(score, log, now=when)
    text = log.read_text()
    assert text.startswith(LOG_HEADER) and text.count(row) == 2
    assert "`abc123`" in row and "| 2/2 | 0 |" in row and "| 1/2 |" in row
    assert "usp_dynamic_region_report (NEEDS_HUMAN)" in row
