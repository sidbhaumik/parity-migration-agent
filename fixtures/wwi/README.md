# WideWorldImporters benchmark

Real stored procedures that Parity's authors did not write: the ETL procedures of Microsoft's
WideWorldImporters data warehouse sample. They load staging tables into slowly changing
dimensions and fact tables, write a lineage log and move an ETL cutoff, all inside
transactions. That is the kind of code a migration actually meets, and harder than the
synthetic procedures in `fixtures/legacy/`.

## Source and license

- Repository: [microsoft/sql-server-samples](https://github.com/microsoft/sql-server-samples),
  `samples/databases/wide-world-importers/wwi-dw-ssdt/wwi-dw-ssdt/`
- Commit: `f0c567a6bd948c94685f3b7fbe6fedbebfe1c883`
- License: MIT ("Microsoft SQL Server Sample Code, Copyright (c) Microsoft Corporation")
- `source/` holds the 27 files exactly as downloaded (UTF-8 BOM and CRLF line endings
  included). Nothing in it is edited.

## Procedures

| File | Procedure | What it does |
|---|---|---|
| 01 | `Integration.GetLineageKey` | Opens a lineage row for a load (parameters `@TableName`, `@NewCutoffTime`; `SYSDATETIME()`; a sequence key) |
| 02 | `Integration.MigrateStagedCityData` | Slowly changing dimension: closes current rows, inserts staged versions |
| 03 | `Integration.MigrateStagedCustomerData` | Same pattern for customers |
| 04 | `Integration.MigrateStagedStockItemData` | Same pattern for stock items |
| 05 | `Integration.MigrateStagedSaleData` | Looks up the dimension keys valid at each row's time (correlated `TOP (1)`), replaces the invoices' fact rows |
| 06 | `Integration.MigrateStagedMovementData` | Key lookups, then `MERGE` into the movement fact |
| 07 | `Integration.MigrateStagedTransactionData` | Key lookups (five dimensions), then appends to the transaction fact |

Each load procedure writes three or four tables: its dimension or fact table, the staging
table (fact loads update it in place), `Integration.Lineage` and `Integration.[ETL Cutoff]`.

Left out: `PopulateDateDimensionForYear` (it calls a table-valued function not included
here), the other `MigrateStaged*` procedures (same patterns as those kept), and the
configuration procedures (partitioning, columnstore, PolyBase: no data to compare).

## What `build.py` changes

`uv run python fixtures/wwi/build.py` writes `schema.sql` and `procedures/` from `source/`:

1. **Text:** removes the UTF-8 BOM and converts CRLF line endings to LF.
2. **Tables kept:** only each file's `CREATE TABLE` batch. Indexes and
   `sp_addextendedproperty` descriptions are dropped.
3. **Foreign keys removed.** Parity's seeds deliberately include orphan keys to test lookups,
   and the fact tables reference a date dimension that isn't included.
4. **Storage options removed:** the `ON [PS_Date] (...)` partition scheme and the staging
   tables' `MEMORY_OPTIMIZED` / `DURABILITY` option.
5. **`[sysname]` becomes `NVARCHAR (128)`.** That is what `sysname` is, and it lets the seed
   generator treat it as a string.
6. **`[Location]` removed.** It's a `geography` column, which DuckDB has no type for. It's
   dropped from `Dimension.City`, `Integration.City_Staging` and both column lists in
   `MigrateStagedCityData`.
7. **Schemas and sequences added:** `CREATE SCHEMA` for each schema, and `CREATE SEQUENCE`
   for each sequence the tables use as a default. The sequences start at 1,000,000, above any
   key the seeds write, as WWI's own `ReseedAllSequences` procedure ensures after a load.

The procedures are otherwise unchanged, including an upstream typo (`[Last Modifed When]`
in `Movement_Staging`).

## Declarations (`parity.toml`)

These are made by a person, not inferred, and every one is printed in the migration report:

- **`stateful_outputs`:** output tables start from seeded rows. These procedures update and
  append to existing dimensions, facts and the lineage log.
- **`seed_never_null`:** staging tables. The procedures copy staging columns into NOT NULL
  columns, and WWI's staging loads never hold NULLs.
- **`seed_unique`:** the movement staging business key. `MERGE` fails if two source rows
  match one target row.
- **`seed_rows`:** an open lineage row (`Data Load Completed` NULL) for each of the six
  loads. In WWI's ETL, `GetLineageKey` creates it first, and each load procedure fails
  without it. In the `trailing_spaces` seed set these rows use an upper-cased, space-padded
  name: SQL Server's default collation still matches it, and an exact comparison doesn't.
- **`seed_unique_together`:** each dimension has one version per business ID and
  `[Valid From]`, as WWI's own loads guarantee. The fact loads look up keys with
  `TOP (1) ... ORDER BY [Valid From]`, and SQL Server breaks ties there arbitrarily. Without
  this rule the `duplicates` and `boundary_dates` sets created ties, and no model could match
  the legacy output (see the first WWI run in `docs/EVAL_LOG.md`).
- **`compare` rules:** keys that sequences or IDENTITY assign to new rows are not compared,
  and lineage times set from `SYSDATETIME()` are compared only as NULL or not NULL.
- **`parameters`:** six `@TableName` / `@NewCutoffTime` pairs for `GetLineageKey`. Each seed
  set picks one by a hash of its label. The dbt models read them as `var('TableName')` and
  `var('NewCutoffTime')`.

A seed set on which a legacy procedure itself raises an error is skipped and reported, never
counted as clean. With these declarations, every procedure runs without error on every
generated seed set (`tests/test_wwi.py`).

## Checking the harness

`tests/wwi_models/` holds hand-written dbt models for `GetLineageKey` and
`MigrateStagedCityData`, used only by the tests and never shown to the agent. They verify
on every seed set. Three broken versions are each caught:
- exact string matching instead of SQL Server's collation;
- closing off every dimension row instead of only the current one;
- ignoring the `@TableName` parameter.

There are no reference models for the other procedures. `evals/score.py --truth legacy`
re-checks every VERIFIED migration against the legacy procedures themselves, run in SQL
Server on seed numbers the run never used.
