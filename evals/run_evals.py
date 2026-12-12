"""Run `parity migrate` several times, score each run and log it in docs/EVAL_LOG.md.

    uv run python evals/run_evals.py --runs 3 --max-budget-usd 10

Each run is billed (agent sessions) and needs the local SQL Server. Each gets a fresh output
folder under out/, so no run sees another's models. The budget applies to each run.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
for extra in (REPO / "src", REPO):  # run as a script: the editable install may be skipped
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from evals.score import DEFAULT_FRESH_SEEDS, format_score, log_row, score_run  # noqa: E402
from parity.migrate import MigrateConfig, migrate  # noqa: E402

LOG = REPO / "docs" / "EVAL_LOG.md"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--max-budget-usd", type=float, default=10.0, help="per run")
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--legacy", type=Path, default=REPO / "fixtures" / "legacy")
    parser.add_argument("--out-root", type=Path, default=REPO / "out")
    parser.add_argument("--log", type=Path, default=LOG)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_FRESH_SEEDS))
    args = parser.parse_args(argv)

    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    false_verified = 0
    for n in range(1, args.runs + 1):
        out = args.out_root / f"eval-{stamp}-{n}"
        print(f"=== run {n}/{args.runs}: {out}", file=sys.stderr)
        cfg = MigrateConfig(
            legacy_dir=args.legacy,
            out_dir=out,
            max_attempts=args.max_attempts,
            max_budget_usd=args.max_budget_usd,
        )
        asyncio.run(migrate(cfg, log=lambda m: print(m, file=sys.stderr)))
        score = score_run(out / "migration.json", args.legacy, tuple(args.seeds))
        (out / "score.json").write_text(score.model_dump_json(indent=2))
        print(format_score(score))
        print("Logged: " + log_row(score, args.log) + "\n")
        false_verified += score.false_verified
    return 1 if false_verified else 0


if __name__ == "__main__":
    sys.exit(main())
