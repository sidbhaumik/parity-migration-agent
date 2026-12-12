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

## WWI benchmark

`fixtures/wwi/`: 7 ETL procedures from Microsoft's WideWorldImporters data warehouse sample
(MIT; origin and every adaptation in `fixtures/wwi/README.md`). Not written for this project.
They cover parameters, `SYSDATETIME()`, sequence keys, transactions, slowly changing
dimensions, correlated `TOP (1)` lookups and `MERGE`. No reference models exist, so
"False VERIFIED" re-runs each VERIFIED migration against the legacy procedures themselves
in SQL Server, on seed numbers 100-102 (27 sets) the run never used
(`evals/score.py --legacy fixtures/wwi --truth legacy`). Kept apart from the table below
because the fixture, the declared comparison rules and the difficulty all differ.

| Date (UTC) | Run | Prompt | Tiers | Verified | False VERIFIED | Attempts (failed) | Edge catches | Cost | Wall | Not verified |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-12 16:40 | out/wwi1 ($10 cap) | `e9edf710520191ee` | opus-5-5@medium, opus-5-5@high | 4/7 | 0 | 18 (14) | 14/14 | $7.27 | 2011 s | MigrateStagedSaleData, MigrateStagedMovementData, MigrateStagedTransactionData (MISMATCH) |

| Procedure | Status | Attempts | Cost |
|---|---|---|---|
| GetLineageKey | VERIFIED | 1 | $0.15 |
| MigrateStagedCityData | VERIFIED | 1 | $0.27 |
| MigrateStagedCustomerData | VERIFIED | 1 | $0.24 |
| MigrateStagedStockItemData | VERIFIED | 1 | $0.26 |
| MigrateStagedSaleData | MISMATCH | 5 (medium, then high) | $2.72 |
| MigrateStagedMovementData | MISMATCH | 3 (high) | $1.06 |
| MigrateStagedTransactionData | MISMATCH | 6 (medium, then high) | $2.58 |

What failed and why:

- **The three fact loads fail on ties that SQL Server breaks arbitrarily.** Their key lookup
  is `SELECT TOP (1) ... ORDER BY [Valid From]` with no tie-breaker. When two versions of a
  dimension row share a `Valid From`, SQL Server may return either, and the choice depends
  on the plan, not the data. Every one of the 14 failed attempts was first caught on
  `duplicates` (12) or `boundary_dates` (2), the only sets with such ties. In Sale's seeds:
  0 tied lookups in `typical`, `nulls` and `unicode`; 57-95 per `duplicates` set; 6 per
  `boundary_dates` set. Sale's failing rows differ only in looked-up keys. Movement and
  Transaction fail on the same sets with the same lookup (ties counted for Sale only).
- **The agent diagnosed this itself.** All three MISMATCH notes name the non-unique
  `ORDER BY`, list the tie rules tried (lowest key, highest key, mixed), give a case where
  SQL Server breaks the same tied pair two ways for different rows, and recommend adding a
  tie-breaker to the legacy `ORDER BY`. They left MISMATCH for a human rather than claiming
  success. In this case MISMATCH is the right answer: no model can reproduce an arbitrary
  choice.
- **Friction:** dbt YAML tests on columns with spaces (`"Stock Item Key"`) failed to bind
  in several drafts, costing builds. Verification stops at the first failing seed set, so
  most sets were never checked for the three MISMATCH procedures.
- **Fixed after the run, in the seeds, not the agent.** The run above is logged as it
  happened. Afterwards, `parity.toml` declares each dimension's own rule:
  `seed_unique_together` makes the business ID plus `[Valid From]` unique, so the seeds no
  longer create versions SQL Server must choose between arbitrarily. The declaration is
  printed in every report. The analyzer now also reports `top_order_by` at every
  `TOP ... ORDER BY`. That's advisory: it doesn't change routing.
  - **Re-verification, no model calls (2026-12-12):** the models this run left in place
    (`docs/sample/wwi/models`) give **7/7 VERIFIED**, on the run's 18 seed sets and on 27
    fresh sets (seeds 100-102), against SQL Server.
  - **The checks still catch wrong models.** A mutant of the Sale lookup that picks the
    latest dimension version instead of the earliest is caught on all 16 non-empty seed
    sets. The three hand-model mutants in `tests/test_wwi.py` are still caught.
  - **The trade-off:** Parity no longer tests these procedures on data that breaks the
    dimension rule. On such data the legacy output isn't defined.
  - **Not re-run with the agent:** a new agent run would see the `top_order_by` warning
    and tie-free seeds; its cost and attempts are unmeasured.

Harness changes this benchmark required, all tested in `tests/test_wwi.py`: bracketed names
with spaces mapped to safe dbt model names (prefixed with the procedure name when several
procedures write one table); output tables that start from seeded rows; procedure
parameters passed as `EXEC` arguments and dbt `var()`s (the model guard now allows
`var('Name')` with a literal name); declared comparison rules (ignored surrogate keys,
presence-only clock columns) printed in every report; datetime2 and varbinary seeds;
composite and named primary keys; UPDATE/DELETE through an alias resolved to the real
table (the analyzer had reported the alias as an output); seed sets on which the legacy
procedure itself fails are skipped and reported, never counted as clean. The `trailing_spaces`
set now also applies to declared rows. Without that, a hand-written model with exact string
matching instead of SQL Server's collation passed. A full report and the agent's models are
in `docs/sample/wwi/`.

## Migration runs

| Date (UTC) | Run | Prompt | Tiers | Verified | False VERIFIED | Attempts (failed) | Edge catches | Cost | Wall | Not verified |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-12 01:26 | eval-20261212-0117-1 | `6af0caf5caa1afc3` | opus-5-5@medium, opus-5-5@high | 7/7 | 0 | 9 (2) | 2/2 | $1.18 | 516 s | usp_dynamic_region_report (NEEDS_HUMAN) |
| 2026-12-12 01:34 | eval-20261212-0117-2 | `6af0caf5caa1afc3` | opus-5-5@medium, opus-5-5@high | 7/7 | 0 | 9 (2) | 2/2 | $1.18 | 465 s | usp_dynamic_region_report (NEEDS_HUMAN) |
| 2026-12-12 01:43 | eval-20261212-0117-3 | `6af0caf5caa1afc3` | opus-5-5@medium, opus-5-5@high | 7/7 | 0 | 9 (2) | 2/2 | $1.11 | 443 s | usp_dynamic_region_report (NEEDS_HUMAN) |
