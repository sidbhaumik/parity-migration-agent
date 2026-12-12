"""Score a `parity migrate` run. No model calls.

    uv run python evals/score.py out/run1/migration.json [--seeds 100 101 102]
        [--log docs/EVAL_LOG.md] [--legacy fixtures/wwi --truth legacy]

Metrics:
- verified rate: VERIFIED procedures out of those sent to the agent. Procedures skipped as
  out of scope (dynamic SQL) are reported apart as expected NEEDS_HUMAN.
- false-VERIFIED rate: each VERIFIED procedure's dbt models are run again on fresh seed
  numbers the run never used. Any failure there is a false VERIFIED. The ground truth is
  either the hand-written reference models' output (`--truth reference`, the default; they
  match SQL Server row for row, see Phase 3; DuckDB only) or the legacy procedures themselves
  run in SQL Server on those seeds (`--truth legacy`; for benchmarks with no reference
  models, such as fixtures/wwi).
- attempts, sessions, effort, cost and time per procedure.
- edge-case catch rate: failed attempts whose first failing seed set was an edge-case set,
  out of all failed attempts. Verification runs the sets in order (sample, typical, then the
  edge cases) and stops at the first failure, so those mistakes passed sample and typical.

This script reads evals/reference; the agent never runs it and has no tool that can.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

REPO = Path(__file__).resolve().parent.parent
if str(REPO / "src") not in sys.path:  # run as a script: the editable install may be skipped
    sys.path.insert(0, str(REPO / "src"))

from parity.analyze import ProcedureAnalysis  # noqa: E402
from parity.models import RunReport  # noqa: E402
from parity.verify import (  # noqa: E402
    LegacyOutputs,
    LegacyProject,
    SeedSet,
    TargetRunner,
    load_legacy_project,
    model_name,
    run_legacy,
    verification_seed_sets,
    verify_project,
)
from parity.verify.mssql import MssqlSettings, require_reachable  # noqa: E402

REFERENCE_DIR = REPO / "evals" / "reference"
LEGACY_DIR = REPO / "fixtures" / "legacy"
DEFAULT_FRESH_SEEDS = (100, 101, 102)
BASE_SETS = frozenset({"sample", "typical"})
SCORE_FILE = "score.json"


class ProcedureScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    procedure: str
    status: str
    attempts: int
    efforts: list[str]
    cost_usd: float
    duration_s: float
    fresh_check: str  # VERIFIED / MISMATCH / NEEDS_HUMAN / "not VERIFIED" / "no reference"
    false_verified: bool = False
    fresh_failing: list[str] = []
    fresh_skipped: int = 0  # fresh seed sets the legacy procedure itself failed on


class Score(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run: str
    started_at: str
    prompt_sha256: str
    tiers: list[str]
    truth: str = "reference"  # "reference" (hand-written models) or "legacy" (SQL Server)
    fresh_seed_sets: list[str]
    migrated: int
    verified: int
    verified_rate: float
    out_of_scope: int
    false_verified: int
    false_verified_rate: float  # over VERIFIED procedures that have a reference
    attempts_total: int
    failed_attempts: int
    edge_caught: int
    edge_catch_rate: float | None
    catches_by_seed_set: dict[str, int]
    total_cost_usd: float
    wall_seconds: float
    procedures: list[ProcedureScore]


# --- reference outputs (ground truth) -------------------------------------------------------


def _has_reference(analysis: ProcedureAnalysis, reference_dir: Path) -> bool:
    models = {p.stem for p in (reference_dir / "models").rglob("*.sql")}
    return all(model_name(t) in models for t in analysis.outputs)


def reference_outputs(
    project: LegacyProject,
    seeds: Sequence[SeedSet],
    analyses: Sequence[ProcedureAnalysis],
    work_dir: Path,
    reference_dir: Path = REFERENCE_DIR,
) -> LegacyOutputs:
    runner = TargetRunner(reference_dir, project.tables, work_dir)
    models = sorted({model_name(t) for a in analyses for t in a.outputs})
    out: LegacyOutputs = {}
    for seed in seeds:
        result = runner.run(seed, models)
        if not result.built:
            raise RuntimeError(f"reference models did not build on {seed.label}: "
                               f"{result.messages[:3]}")  # fmt: skip
        out[seed.label] = {
            a.name: {t: result.outputs[model_name(t)] for t in a.outputs}  # type: ignore[misc]
            for a in analyses
        }
    return out


# --- scoring --------------------------------------------------------------------------------


def legacy_truth(
    project: LegacyProject, seeds: Sequence[SeedSet], analyses: Sequence[ProcedureAnalysis]
) -> LegacyOutputs:
    settings = MssqlSettings.from_env()
    require_reachable(settings)
    return run_legacy(settings, project, seeds, analyses)


def score_run(
    json_path: Path,
    legacy_dir: Path = LEGACY_DIR,
    seeds: Sequence[int] = DEFAULT_FRESH_SEEDS,
    reference_dir: Path = REFERENCE_DIR,
    truth: str = "reference",
) -> Score:
    json_path = Path(json_path)
    report = RunReport.model_validate_json(json_path.read_text())
    out_dir = json_path.parent
    project = load_legacy_project(legacy_dir)
    by_name = {a.name: a for a in project.analyses}

    used = {int(label.split(":")[1]) for label in report.seed_sets if ":" in label}
    if used & set(seeds):
        raise ValueError(f"fresh seeds {sorted(used & set(seeds))} were used by the run")
    fresh = [s for s in verification_seed_sets(project, tuple(seeds)) if s.name != "sample"]

    verified = [p for p in report.procedures if p.migration.status == "VERIFIED"]
    if truth not in {"reference", "legacy"}:
        raise ValueError(f"unknown truth {truth!r}")
    named = [by_name[p.migration.procedure] for p in verified if p.migration.procedure in by_name]
    checkable = [a for a in named if truth == "legacy" or _has_reference(a, reference_dir)]
    fresh_results = {}
    if checkable:
        work = out_dir / ".parity" / "score"
        expected = (
            legacy_truth(project, fresh, checkable)
            if truth == "legacy"
            else reference_outputs(project, fresh, checkable, work / "reference", reference_dir)
        )
        found = verify_project(project, checkable, expected, out_dir, fresh, work_dir=work / "run")
        for r in found:
            fresh_results[r.procedure] = r

    scores = []
    for p in report.procedures:
        m = p.migration
        r = fresh_results.get(m.procedure)
        if m.status != "VERIFIED":
            check = "not VERIFIED"
        elif r is None:
            check = "no reference"
        else:
            check = r.status
        scores.append(
            ProcedureScore(
                procedure=m.procedure,
                status=m.status,
                attempts=m.attempts,
                efforts=[s.effort for s in p.sessions],
                cost_usd=p.cost_usd,
                duration_s=p.duration_s,
                fresh_check=check,
                false_verified=r is not None and r.status != "VERIFIED",
                fresh_failing=[] if r is None else
                sorted({d.seed_set for d in r.diffs if not d.clean}),
                fresh_skipped=0 if r is None else len(r.skipped),
            )
        )  # fmt: skip

    attempts = [a for p in report.procedures for s in p.sessions for a in s.attempt_log]
    failed = [a for a in attempts if a.status != "VERIFIED" and a.first_failing_seed_set]
    by_set = Counter(a.first_failing_seed_set.split(":")[0] for a in failed)  # type: ignore[union-attr]
    edge = sum(n for name, n in by_set.items() if name not in BASE_SETS)
    migrated = [p for p in report.procedures if p.session != "skipped"]
    false_count = sum(s.false_verified for s in scores)
    return Score(
        run=str(json_path),
        started_at=report.started_at,
        prompt_sha256=report.prompt_sha256,
        tiers=report.tiers,
        truth=truth,
        fresh_seed_sets=[s.label for s in fresh],
        migrated=len(migrated),
        verified=len(verified),
        verified_rate=round(len(verified) / len(migrated), 3) if migrated else 0.0,
        out_of_scope=sum(p.session == "skipped" for p in report.procedures),
        false_verified=false_count,
        false_verified_rate=round(false_count / len(checkable), 3) if checkable else 0.0,
        attempts_total=sum(m.migration.attempts for m in report.procedures),
        failed_attempts=len(failed),
        edge_caught=edge,
        edge_catch_rate=round(edge / len(failed), 3) if failed else None,
        catches_by_seed_set=dict(sorted(by_set.items())),
        total_cost_usd=report.total_cost_usd,
        wall_seconds=report.wall_seconds,
        procedures=scores,
    )


# --- output ---------------------------------------------------------------------------------


def format_score(score: Score) -> str:
    lines = [
        f"Run: {score.run}  (prompt {score.prompt_sha256}, tiers {', '.join(score.tiers)})",
        f"Verified: {score.verified}/{score.migrated} ({score.verified_rate:.0%}), "
        f"out of scope: {score.out_of_scope}",
        f"False VERIFIED on {len(score.fresh_seed_sets)} fresh seed sets "
        f"(truth: {score.truth}): "
        f"{score.false_verified} ({score.false_verified_rate:.0%})",
        f"Attempts: {score.attempts_total}, failed: {score.failed_attempts}, first caught by "
        f"an edge-case set: {score.edge_caught}"
        + ("" if score.edge_catch_rate is None else f" ({score.edge_catch_rate:.0%})")
        + (f"  {score.catches_by_seed_set}" if score.catches_by_seed_set else ""),
        f"Cost: ${score.total_cost_usd:.2f}, wall time {score.wall_seconds:.0f} s",
        "",
        f"{'procedure':<38} {'status':<12} {'att':>3} {'effort':<14} {'cost':>6} "
        f"{'fresh check':<12}",
    ]
    for p in score.procedures:
        lines.append(
            f"{p.procedure:<38} {p.status:<12} {p.attempts:>3} "
            f"{'>'.join(p.efforts) or '-':<14} {p.cost_usd:>6.2f} {p.fresh_check:<12}"
            + (f" failing: {', '.join(p.fresh_failing[:4])}" if p.fresh_failing else "")
        )
    return "\n".join(lines)


LOG_HEADER = """# Eval log

One row per scored `parity migrate` run (`evals/score.py --log`). "False VERIFIED" re-runs
every VERIFIED procedure on fresh seed numbers against the reference models; it must be 0.
"Edge catches" counts failed attempts first caught by an edge-case seed set (they passed
sample and typical). Prompt changes are general rules only, never fixture-specific hints.

"""
_LOG_COLUMNS = ["Date (UTC)", "Run", "Prompt", "Tiers", "Verified", "False VERIFIED",
                "Attempts (failed)", "Edge catches", "Cost", "Wall", "Not verified"]  # fmt: skip
LOG_HEADER += "| " + " | ".join(_LOG_COLUMNS) + " |\n|" + "---|" * len(_LOG_COLUMNS) + "\n"


def log_row(score: Score, log_path: Path, now: datetime | None = None) -> str:
    when = (now or datetime.now(UTC)).strftime("%Y-%m-%d %H:%M")
    tiers = ", ".join(t.replace("claude-", "") for t in score.tiers)
    not_verified = ", ".join(
        f"{p.procedure.split('.')[-1]} ({p.status})" for p in score.procedures
        if p.status != "VERIFIED"
    ) or "none"  # fmt: skip
    edge = f"{score.edge_caught}/{score.failed_attempts}" if score.failed_attempts else "0/0"
    row = (
        f"| {when} | {Path(score.run).parent.name} | `{score.prompt_sha256}` | {tiers} "
        f"| {score.verified}/{score.migrated} | {score.false_verified} "
        f"| {score.attempts_total} ({score.failed_attempts}) | {edge} "
        f"| ${score.total_cost_usd:.2f} | {score.wall_seconds:.0f} s | {not_verified} |"
    )
    log_path = Path(log_path)
    if not log_path.is_file():
        log_path.write_text(LOG_HEADER)
    with log_path.open("a") as f:
        f.write(row + "\n")
    return row


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("report", type=Path, help="migration.json from parity migrate")
    parser.add_argument("--legacy", type=Path, default=LEGACY_DIR)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_FRESH_SEEDS))
    parser.add_argument("--log", type=Path, help="append a row to this eval log")
    parser.add_argument("--truth", choices=["reference", "legacy"], default="reference",
                        help="ground truth for the fresh-seed check")  # fmt: skip
    args = parser.parse_args(argv)
    score = score_run(args.report, args.legacy, tuple(args.seeds), truth=args.truth)
    (args.report.parent / SCORE_FILE).write_text(score.model_dump_json(indent=2))
    print(format_score(score))
    if args.log:
        print("\nLogged: " + log_row(score, args.log))
    return 1 if score.false_verified else 0


if __name__ == "__main__":
    sys.exit(main())
