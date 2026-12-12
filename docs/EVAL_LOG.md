# Eval log

One row per scored `parity migrate` run (`evals/score.py --log`). "False VERIFIED" re-runs
every VERIFIED procedure on fresh seed numbers against the reference models; it must be 0.
"Edge catches" counts failed attempts first caught by an edge-case seed set (they passed
sample and typical). Prompt changes are general rules only, never fixture-specific hints.

## Databricks re-verification

`parity verify-target databricks` on a finished run: models translated from DuckDB SQL with
sqlglot (no model call), built with dbt-databricks in per-run scratch schemas, diffed
against SQL Server. Kept above the table below, which `evals/score.py --log` appends to.

| Date (UTC) | Source run | Seed sets | Verified | Mismatch | Not portable | Wall | Warehouse | Schemas left |
|---|---|---|---|---|---|---|---|---|
| 2026-12-12 04:22 | eval-20261212-0117-1 (quick) | 3 | 6/6 | 0 | 1 (07: `hugeint`) | 186 s | serverless 2X-Small | 0 |
| 2026-12-12 04:26 | eval-20261212-0117-1 | 19 | 6/6 | 0 | 1 (07: `hugeint`) | 535 s | serverless 2X-Small | 0 |

Warehouse time for both, including the 10-minute auto-stop, was roughly 25 minutes on a
2X-Small serverless warehouse (estimate; the exact DBUs appear in `system.billing.usage`).
07's model uses DuckDB's `hugeint` for exact cents, which has no Databricks type, so it is
reported, not rewritten. 01's `ß` workaround verified on Databricks unchanged.

## Migration runs

| Date (UTC) | Run | Prompt | Tiers | Verified | False VERIFIED | Attempts (failed) | Edge catches | Cost | Wall | Not verified |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-12 01:26 | eval-20261212-0117-1 | `6af0caf5caa1afc3` | opus-5-5@medium, opus-5-5@high | 7/7 | 0 | 9 (2) | 2/2 | $1.18 | 516 s | usp_dynamic_region_report (NEEDS_HUMAN) |
| 2026-12-12 01:34 | eval-20261212-0117-2 | `6af0caf5caa1afc3` | opus-5-5@medium, opus-5-5@high | 7/7 | 0 | 9 (2) | 2/2 | $1.18 | 465 s | usp_dynamic_region_report (NEEDS_HUMAN) |
| 2026-12-12 01:43 | eval-20261212-0117-3 | `6af0caf5caa1afc3` | opus-5-5@medium, opus-5-5@high | 7/7 | 0 | 9 (2) | 2/2 | $1.11 | 443 s | usp_dynamic_region_report (NEEDS_HUMAN) |
