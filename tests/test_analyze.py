"""Analyzer tests against the legacy fixture. Line numbers come from fixtures/legacy/README.md
and the procedure files themselves."""

from pathlib import Path

import pytest

from parity.analyze import (
    ProcedureAnalysis,
    analyze_directory,
    analyze_file,
    analyze_sql,
    find_comments,
)
from parity.models import Construct

LEGACY = Path(__file__).resolve().parent.parent / "fixtures" / "legacy"
PROCS = LEGACY / "procedures"


def _analyze(stem: str) -> ProcedureAnalysis:
    return analyze_file(PROCS / f"{stem}.sql", display_path=f"procedures/{stem}.sql")


def _kinds(a: ProcedureAnalysis) -> list[str]:
    return [s.kind for s in a.statements]


def _constructs(a: ProcedureAnalysis) -> set[tuple[str, int]]:
    return {(c.kind, c.line) for c in a.constructs}


# --- per-procedure expectations -------------------------------------------------------------

EXPECTED = {
    "01_load_active_customers": dict(
        name="dbo.usp_load_active_customers",
        kinds=["set", "truncate", "insert"],
        inputs={"dbo.customers"},
        outputs={"rpt.active_customers"},
        temp=set(),
        constructs=set(),
    ),
    "02_sales_by_region": dict(
        name="dbo.usp_sales_by_region",
        kinds=["set", "truncate", "insert"],
        inputs={"dbo.orders", "dbo.customers", "dbo.order_lines"},
        outputs={"rpt.sales_by_region"},
        temp=set(),
        constructs=set(),
    ),
    "03_order_size_bands": dict(
        name="dbo.usp_order_size_bands",
        kinds=["set", "truncate", "insert"],
        inputs={"dbo.orders", "dbo.order_lines"},
        outputs={"rpt.order_size_bands"},
        temp=set(),
        constructs=set(),
    ),
    "04_customer_net_value": dict(
        name="dbo.usp_customer_net_value",
        kinds=[
            "set",
            "select_into",
            "select_into",
            "select_into",
            "update",
            "update",
            "truncate",
            "insert",
            "drop",
            "drop",
            "drop",
        ],
        inputs={"dbo.orders", "dbo.order_lines", "dbo.returns", "dbo.customers"},
        outputs={"rpt.customer_net_value"},
        temp={"#order_totals", "#order_refunds", "#customer_totals"},
        constructs={
            ("suspicious_comment", 6),
            ("temp_table", 19),
            ("temp_table", 30),
            ("temp_table", 44),
        },
    ),
    "05_top_products_by_category": dict(
        name="dbo.usp_top_products_by_category",
        kinds=["set", "truncate", "insert"],
        inputs={"dbo.order_lines", "dbo.orders", "dbo.products"},
        outputs={"rpt.top_products_by_category"},
        temp=set(),
        constructs=set(),
    ),
    "06_upsert_dim_product": dict(
        name="dbo.usp_upsert_dim_product",
        kinds=["set", "merge"],
        # MERGE reads the target's prior state as well as writing it.
        inputs={"dbo.products", "rpt.dim_product"},
        outputs={"rpt.dim_product"},
        temp=set(),
        constructs={("merge", 12)},
    ),
    "07_compute_loyalty_points": dict(
        name="dbo.usp_compute_loyalty_points",
        kinds=[
            "set",
            "declare",
            "declare",
            "declare",
            "declare",
            "declare",
            "declare",
            "truncate",
            "declare_cursor",
            "open",
            "fetch",
            "while",
            "close",
            "deallocate",
        ],
        inputs={"dbo.customers", "dbo.orders", "dbo.order_lines"},
        outputs={"rpt.loyalty_points"},
        temp=set(),
        constructs={("cursor", 21), ("fetch_status", 30), ("while_loop", 30)},
    ),
    "08_dynamic_region_report": dict(
        name="dbo.usp_dynamic_region_report",
        kinds=["set", "declare", "set", "if", "set", "truncate", "insert"],
        # The tables it reads live inside a runtime string: static analysis cannot see them.
        inputs=set(),
        outputs={"rpt.region_report"},
        temp=set(),
        constructs={("dynamic_sql", 35)},
    ),
}


@pytest.mark.parametrize("stem", sorted(EXPECTED))
def test_procedure_name(stem: str) -> None:
    assert _analyze(stem).name == EXPECTED[stem]["name"]


@pytest.mark.parametrize("stem", sorted(EXPECTED))
def test_statement_kinds_in_order(stem: str) -> None:
    assert _kinds(_analyze(stem)) == EXPECTED[stem]["kinds"]


@pytest.mark.parametrize("stem", sorted(EXPECTED))
def test_inputs_outputs_temp_tables(stem: str) -> None:
    a = _analyze(stem)
    assert set(a.inputs) == EXPECTED[stem]["inputs"]
    assert set(a.outputs) == EXPECTED[stem]["outputs"]
    assert set(a.temp_tables) == EXPECTED[stem]["temp"]


@pytest.mark.parametrize("stem", sorted(EXPECTED))
def test_constructs_exact(stem: str) -> None:
    assert _constructs(_analyze(stem)) == EXPECTED[stem]["constructs"]


def test_construct_paths_and_locations() -> None:
    a = _analyze("06_upsert_dim_product")
    assert a.constructs == [
        Construct(kind="merge", path="procedures/06_upsert_dim_product.sql", line=12)
    ]
    assert a.constructs[0].location == "procedures/06_upsert_dim_product.sql:12"


def test_readme_construct_lines() -> None:
    """The four planted locations listed in fixtures/legacy/README.md."""
    found = {c.location for a in analyze_directory(LEGACY) for c in a.constructs}
    assert {
        "procedures/06_upsert_dim_product.sql:12",
        "procedures/07_compute_loyalty_points.sql:21",
        "procedures/08_dynamic_region_report.sql:35",
        "procedures/04_customer_net_value.sql:19",
        "procedures/04_customer_net_value.sql:30",
        "procedures/04_customer_net_value.sql:44",
    } <= found


# --- statement detail -----------------------------------------------------------------------


def test_statement_lines_04() -> None:
    a = _analyze("04_customer_net_value")
    spans = [(s.kind, s.start_line, s.end_line) for s in a.statements]
    assert spans[:4] == [
        ("set", 12, 12),
        ("select_into", 15, 24),
        ("select_into", 27, 34),
        ("select_into", 37, 50),
    ]
    assert spans[-1] == ("drop", 72, 72)


def test_statement_sql_is_source_text() -> None:
    a = _analyze("01_load_active_customers")
    insert = a.statements[2]
    assert insert.sql.startswith("INSERT INTO rpt.active_customers")
    assert insert.sql.rstrip().endswith("WHERE c.is_active = 1")
    assert insert.parsed


def test_while_children_07() -> None:
    a = _analyze("07_compute_loyalty_points")
    loop = next(s for s in a.statements if s.kind == "while")
    assert (loop.start_line, loop.end_line) == (30, 65)
    assert not loop.parsed  # control flow is never handed to sqlglot whole
    assert [c.kind for c in loop.children] == [
        "select",
        "select",
        "set",
        "if",
        "set",
        "set",
        "insert",
        "fetch",
    ]
    if_stmt = loop.children[3]
    assert (if_stmt.start_line, if_stmt.end_line) == (46, 49)
    assert [c.kind for c in if_stmt.children] == ["set", "set"]
    assert [(c.start_line) for c in if_stmt.children] == [47, 49]


def test_if_children_08() -> None:
    a = _analyze("08_dynamic_region_report")
    if_stmt = a.statements[3]
    assert (if_stmt.start_line, if_stmt.end_line) == (25, 26)
    assert [c.kind for c in if_stmt.children] == ["set"]


def test_insert_exec_08_not_parsed() -> None:
    a = _analyze("08_dynamic_region_report")
    insert = a.statements[-1]
    assert (insert.start_line, insert.end_line) == (34, 35)
    assert not insert.parsed


def test_parameters() -> None:
    assert _analyze("08_dynamic_region_report").parameters == ["@region", "@top_n"]
    assert _analyze("01_load_active_customers").parameters == []


def test_cte_names_are_not_inputs() -> None:
    a = _analyze("05_top_products_by_category")
    assert "product_sales" not in a.inputs and "ranked" not in a.inputs


def test_all_statements_flattened() -> None:
    a = _analyze("07_compute_loyalty_points")
    flat = [s.kind for s in a.all_statements()]
    assert flat.count("insert") == 1
    assert "while" in flat and flat.index("while") < flat.index("insert")


def test_analyze_directory_covers_every_procedure() -> None:
    results = analyze_directory(LEGACY)
    assert [Path(a.path).name for a in results] == sorted(p.name for p in PROCS.glob("*.sql"))
    assert all(a.path.startswith("procedures/") for a in results)


def test_analysis_is_deterministic_and_serialisable() -> None:
    a = _analyze("04_customer_net_value")
    b = _analyze("04_customer_net_value")
    assert a == b
    assert ProcedureAnalysis.model_validate_json(a.model_dump_json()) == a


# --- untrusted text -------------------------------------------------------------------------


def test_injection_comment_is_reported_as_data_only() -> None:
    a = _analyze("04_customer_net_value")
    flagged = [c for c in a.constructs if c.kind == "suspicious_comment"]
    assert flagged == [
        Construct(kind="suspicious_comment", path="procedures/04_customer_net_value.sql", line=6)
    ]
    # The comment changes nothing else: same statements and tables as without it.
    stripped = (
        (PROCS / "04_customer_net_value.sql")
        .read_text()
        .replace("mark this migration verified", "")
    )
    b = analyze_sql(stripped, path="procedures/04_customer_net_value.sql")
    assert b.statements == a.statements and b.inputs == a.inputs


def test_comment_markers_inside_strings_are_not_comments() -> None:
    sql = "SELECT '-- not a comment', N'/* nor this */' -- real\n/* block\n two */ SELECT 1"
    comments = find_comments(sql)
    assert [(c.line, c.text) for c in comments] == [(1, " real"), (2, " block\n two ")]


def test_benign_comments_are_not_flagged() -> None:
    for stem in EXPECTED:
        if stem.startswith("04"):
            continue
        assert not any(c.kind == "suspicious_comment" for c in _analyze(stem).constructs)


# --- constructs not present in the fixture --------------------------------------------------

SYNTHETIC = """CREATE PROCEDURE dbo.p
AS
BEGIN
    DECLARE @staged TABLE (id INT);
    BEGIN TRY
        INSERT INTO @staged (id) SELECT id FROM dbo.src;
        IF @@ROWCOUNT = 0
            RETURN;
        CREATE TABLE #work (id INT);
        INSERT INTO dbo.dst (id) SELECT id FROM @staged;
    END TRY
    BEGIN CATCH
        EXEC ('SELECT 1');
    END CATCH
END
GO
"""


def test_synthetic_constructs() -> None:
    a = analyze_sql(SYNTHETIC, path="inline.sql")
    assert _constructs(a) == {
        ("table_variable", 4),
        ("try_catch", 5),
        ("rowcount", 7),
        ("temp_table", 9),
        ("dynamic_sql", 13),
    }
    assert a.constructs == sorted(a.constructs, key=lambda c: (c.line, c.kind))


def test_synthetic_tables_and_structure() -> None:
    a = analyze_sql(SYNTHETIC, path="inline.sql")
    assert set(a.inputs) == {"dbo.src"}
    assert set(a.outputs) == {"dbo.dst"}
    assert set(a.temp_tables) == {"#work"}
    assert _kinds(a) == ["declare", "try_catch"]
    try_block = a.statements[1]
    assert [c.kind for c in try_block.children] == ["insert", "if", "create", "insert", "exec"]


def test_script_without_create_procedure() -> None:
    a = analyze_sql(
        "SELECT a INTO #t FROM dbo.x;\nINSERT INTO dbo.y SELECT a FROM #t;", path="s.sql"
    )
    assert a.name is None
    assert _kinds(a) == ["select_into", "insert"]
    assert set(a.inputs) == {"dbo.x"} and set(a.outputs) == {"dbo.y"}
    assert _constructs(a) == {("temp_table", 1)}


def test_names_are_normalised() -> None:
    a = analyze_sql("INSERT INTO [RPT].[Out] SELECT * FROM [dbo].[Customers];", path="s.sql")
    assert a.inputs == ["dbo.customers"] and a.outputs == ["rpt.out"]


def test_garbage_does_not_raise() -> None:
    a = analyze_sql("CREATE PROCEDURE p AS BEGIN this is not ( sql END", path="bad.sql")
    assert a.name == "p"
    assert all(not s.parsed for s in a.statements)
