# WideWorldImporters OLTP: triage of 135 real procedures

Every stored procedure in Microsoft's WideWorldImporters OLTP sample database, sorted by
`parity triage` into what Parity can migrate and what it can't, and why. No model calls and
no database: this measures the first question of a real migration, how much of the estate is
migratable at all. Nothing here has been migrated yet.

## Source and license

- Repository: [microsoft/sql-server-samples](https://github.com/microsoft/sql-server-samples),
  `samples/databases/wide-world-importers/wwi-ssdt/wwi-ssdt/*/Stored Procedures/`
- Commit: `f0c567a6bd948c94685f3b7fbe6fedbebfe1c883` (the same as `fixtures/wwi/`)
- License: MIT ("Microsoft SQL Server Sample Code, Copyright (c) Microsoft Corporation")
- `source/` holds the 135 files exactly as downloaded (356,918 bytes; every file's size was
  checked against GitHub's listing). Nothing in it is edited. Tables, views and functions
  were not downloaded: the triage doesn't need them.

## What `build.py` changes

`uv run python fixtures/wwi_oltp/build.py` writes `procedures/<Schema>.<Name>.sql`:

1. removes the UTF-8 byte order mark and converts CRLF line endings to LF;
2. keeps only the batch holding `CREATE PROCEDURE`. Seven DataLoadSimulation files start
   with a comment and a `DROP PROCEDURE IF EXISTS ... GO` batch.

## Result

`uv run parity triage fixtures/wwi_oltp --out fixtures/wwi_oltp/TRIAGE.md`. Full table in
[TRIAGE.md](TRIAGE.md).

| Verdict | Procedures | What it means |
|---|---|---|
| in scope | 59 (44%) | Parity's rules allow it (readiness below) |
| random | 25 (19%) | uses `RAND`/`NEWID`: output differs on every run |
| result_set | 20 (15%) | returns rows to the caller and writes no tables |
| calls_procedure | 17 (13%) | calls another procedure; Parity migrates one at a time |
| dynamic_sql | 13 (10%) | builds SQL from strings at run time |
| no_outputs | 1 (1%) | writes nothing and returns nothing |

The verdict is the first rule broken. Counting every rule broken: random 29,
calls_procedure 20, dynamic_sql 14, ddl 2.

By schema:

| Schema | Procedures | Verdicts |
|---|---|---|
| WebApi | 53 | 51 in scope, 2 result_set |
| DataLoadSimulation | 42 | 25 random, 14 calls_procedure, 2 in scope, 1 no_outputs |
| Application | 14 | 12 dynamic_sql, 2 calls_procedure (configuration and DDL) |
| Integration | 13 | 13 result_set (the change-extraction procedures) |
| Website | 11 | 6 in scope, 5 result_set |
| Sequences | 2 | 1 dynamic_sql, 1 calls_procedure |

**"In scope" isn't the same as "the harness can run it today."** Of the 59:

- 15 `WebApi.Delete*`: one `DELETE` by ID. They need the OLTP tables and an ID parameter.
- 36 `WebApi.Insert*FromJson` / `Update*FromJson`: CRUD driven by JSON (`OPENJSON`). They
  need declared JSON parameter values per seed set, and DuckDB has no `OPENJSON`. 15 also
  return the new keys with `OUTPUT inserted...` (advisory: those rows are not compared).
- 2 DataLoadSimulation (`AddSpecialDeals`, `AddStockItems`): fixed `INSERT`s.
- 6 Website: 3 take table-valued parameters (`READONLY`), which the harness can't pass yet;
  `ActivateWebsiteLogon` and `ChangePassword` hash passwords; `RecordVehicleTemperature`
  parses JSON.

Every one also needs the OLTP schema built for SQL Server and DuckDB. That means 54 tables,
many system-versioned (temporal) with `_Archive` history tables, plus memory-optimized tables
and row-level security. None of that has been adapted yet.

The 20 `result_set` procedures, including all 13 change-extraction procedures, are the
biggest gain still open. They become in scope once the harness compares returned rows as
well as written tables.

## What the triage found in Parity

Running the analyzer on this code exposed three bugs, all fixed with tests in
`tests/test_triage.py`:

1. **`WITH EXECUTE AS OWNER` hid the body.** The header parser took the `AS` of
   `EXECUTE AS` as the start of the body. With the parameters in parentheses, the first
   statement was then swallowed, so all 36 WebApi Update and Delete procedures showed no
   outputs. The first WWI fixture has the same option, but its first statement was
   `SET NOCOUNT ON`, so the slip was harmless there. Parameters in parentheses weren't
   collected either.
2. **`DELETE schema.table WHERE ...` (no `FROM`) had no target.** sqlglot stores that table
   elsewhere in the tree. The procedure looked read-only.
3. **A call after a `DECLARE` without a semicolon was missed.** Four DataLoadSimulation
   procedures pick a random employee with `EXEC ...GetRandomEmployeePerson` on the line
   after a `DECLARE`. The splitter joins the two lines, so the call is now found from tokens
   instead. Without this, those four counted as in scope while really depending on random
   values.

Rules added for this triage, used by `parity migrate` too (out of scope means NEEDS_HUMAN with
no model call): `random`, `ddl`, `calls_procedure`, `environment` (login or session
context), and no table output (`result_set` or `no_outputs`). New constructs that don't
block: `clock`, a `result_set` next to a table write, `json` and `table_parameter`. The last
two route to the higher effort tier. The rules are syntactic, so randomness hidden inside a
function or view isn't seen. WWI's functions don't do that, but other codebases might.
