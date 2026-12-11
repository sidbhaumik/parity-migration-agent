"""Transpiler tests: sqlglot T-SQL -> DuckDB per statement, with the hazards it must report."""

from pathlib import Path

import duckdb
import pytest

from parity.analyze import ProcedureAnalysis, analyze_file, transpile, transpile_sql

PROCS = Path(__file__).resolve().parent.parent / "fixtures" / "legacy" / "procedures"


def _analysis(stem: str) -> ProcedureAnalysis:
    return analyze_file(PROCS / f"{stem}.sql", display_path=f"procedures/{stem}.sql")


def _by_kind(stem: str, kind: str):
    return [t for t in transpile(_analysis(stem)) if t.kind == kind]


def _reasons(t) -> str:
    return " ".join(t.reasons).lower()


# --- whole procedures -----------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(PROCS.glob("*.sql")), ids=lambda p: p.stem)
def test_one_result_per_top_level_statement(path: Path) -> None:
    a = analyze_file(path)
    results = transpile(a)
    assert [(r.index, r.line, r.kind) for r in results] == [
        (i, s.start_line, s.kind) for i, s in enumerate(a.statements)
    ]
    for r in results:
        assert r.status in {"ok", "warning", "untranslatable", "skipped"}
        assert (r.duckdb is None) == (r.status in {"untranslatable", "skipped"})
        assert r.status == "ok" or r.reasons


def test_01_clean() -> None:
    results = transpile(_analysis("01_load_active_customers"))
    assert [r.status for r in results] == ["skipped", "ok", "ok"]
    insert = results[2]
    assert insert.duckdb.startswith("INSERT INTO rpt.active_customers")
    assert "YEAR(" in insert.duckdb.upper()


def test_set_nocount_is_skipped() -> None:
    first = transpile(_analysis("02_sales_by_region"))[0]
    assert first.kind == "set" and first.status == "skipped"
    assert "session option" in _reasons(first)


def test_02_division_and_collation_warnings() -> None:
    (insert,) = _by_kind("02_sales_by_region", "insert")
    assert insert.status == "warning"
    assert "division" in _reasons(insert)
    assert "collation" in _reasons(insert)  # o.status <> 'cancelled'
    assert "isnull" in _reasons(insert)


def test_03_integer_division_and_isnull_typing() -> None:
    (insert,) = _by_kind("03_order_size_bands", "insert")
    assert insert.status == "warning"
    assert "division" in _reasons(insert)
    assert "isnull" in _reasons(insert)
    assert "COALESCE" in insert.duckdb.upper()


def test_04_temp_tables() -> None:
    results = transpile(_analysis("04_customer_net_value"))
    select_intos = [r for r in results if r.kind == "select_into"]
    assert len(select_intos) == 3
    for r in select_intos:
        assert r.status == "warning"
        assert "temp table" in _reasons(r)
        assert r.duckdb.upper().startswith("CREATE TEMPORARY TABLE")
    updates = [r for r in results if r.kind == "update"]
    assert all("temp table" in _reasons(r) for r in updates)


def test_05_window_functions_translate() -> None:
    (insert,) = _by_kind("05_top_products_by_category", "insert")
    assert insert.duckdb is not None
    for fn in ("RANK()", "DENSE_RANK()", "ROW_NUMBER()"):
        assert fn in insert.duckdb.upper()
    assert insert.status == "warning" and "collation" in _reasons(insert)


def test_06_merge_flagged() -> None:
    (merge,) = _by_kind("06_upsert_dim_product", "merge")
    assert merge.line == 12
    assert merge.status == "warning"
    assert "merge" in _reasons(merge)


def test_07_procedural_statements_untranslatable() -> None:
    results = transpile(_analysis("07_compute_loyalty_points"))
    by_kind = {r.kind: r for r in results}
    for kind in ("declare", "declare_cursor", "open", "fetch", "while", "close", "deallocate"):
        assert by_kind[kind].status == "untranslatable", kind
    assert "cursor" in _reasons(by_kind["declare_cursor"])
    assert by_kind["while"].line == 30
    assert by_kind["truncate"].status == "ok"


def test_08_dynamic_sql_untranslatable() -> None:
    results = transpile(_analysis("08_dynamic_region_report"))
    insert = results[-1]
    assert insert.kind == "insert" and insert.status == "untranslatable"
    assert "dynamic sql" in _reasons(insert)
    assert results[3].kind == "if" and results[3].status == "untranslatable"
    # SET @sql = ... is variable assignment, not a session option.
    assert results[2].status == "untranslatable"


# --- single statements ----------------------------------------------------------------------


def test_bit_becomes_boolean() -> None:
    r = transpile_sql("CREATE TABLE t (is_active BIT NOT NULL)")
    assert "BOOLEAN" in r.duckdb.upper() and "BIT" not in r.duckdb.upper()
    assert any("BIT" in f for f in r.fixes)
    r2 = transpile_sql("SELECT CAST(x AS BIT) AS b FROM t")
    assert "BOOLEAN" in r2.duckdb.upper()


def test_clean_statement_runs_in_duckdb() -> None:
    r = transpile_sql("SELECT TOP (2) UPPER(LTRIM(RTRIM(name))) AS n FROM t ORDER BY n")
    assert r.status == "ok", r.reasons
    con = duckdb.connect()
    con.execute("CREATE TABLE t (name VARCHAR)")
    con.execute("INSERT INTO t VALUES (' b '), ('a'), ('c')")
    assert con.execute(r.duckdb).fetchall() == [("A",), ("B",)]


def test_string_plus_becomes_concat_and_keeps_null_semantics() -> None:
    r = transpile_sql("SELECT first_name + ' ' + last_name AS n FROM t ORDER BY id")
    assert r.status == "ok", r.reasons
    assert "+" not in r.duckdb and r.duckdb.count("||") == 2
    con = duckdb.connect()
    con.execute("CREATE TABLE t (id INT, first_name VARCHAR, last_name VARCHAR)")
    con.execute("INSERT INTO t VALUES (1, 'Ada', 'Lovelace'), (2, 'Alan', NULL)")
    assert con.execute(r.duckdb).fetchall() == [("Ada Lovelace",), (None,)]


def test_legacy_comments_are_not_copied_into_duckdb_sql() -> None:
    insert = transpile(_analysis("01_load_active_customers"))[2]
    assert "--" not in insert.duckdb and "/*" not in insert.duckdb
    assert "NULL if either part" not in insert.duckdb


def test_variables_make_statement_untranslatable() -> None:
    r = transpile_sql("SELECT @n = COUNT(*) FROM dbo.orders WHERE customer_id = @id")
    assert r.status == "untranslatable"
    assert "variable" in _reasons(r)


def test_unparseable_statement_untranslatable() -> None:
    r = transpile_sql("DECLARE c CURSOR LOCAL FAST_FORWARD FOR SELECT 1")
    assert r.status == "untranslatable" and r.duckdb is None


def test_never_raises_on_garbage() -> None:
    for sql in ["", "   ", "this is not ( sql", "SELECT FROM WHERE", "END"]:
        r = transpile_sql(sql)
        assert r.status == "untranslatable"
