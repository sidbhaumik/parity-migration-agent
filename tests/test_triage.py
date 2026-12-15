"""Triage rules: which procedures Parity migrates, decided without a model or a database."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from parity.analyze import analyze_directory, analyze_sql
from parity.cli import app
from parity.migrate import out_of_scope_reason
from parity.routing import DEFAULT_TIERS, start_tier
from parity.triage import IN_SCOPE, blocker_counts, render, summary, triage

REPO = Path(__file__).resolve().parent.parent
OLTP = REPO / "fixtures" / "wwi_oltp"


def kinds(body: str, header: str = "CREATE PROCEDURE p AS") -> set[str]:
    return {c.kind for c in analyze_sql(f"{header} BEGIN {body}; END", "p.sql").constructs}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("SELECT @x = a FROM t", set()),
        ("SELECT a FROM t", {"result_set"}),
        ("WITH c AS (SELECT a FROM t) SELECT a FROM c", {"result_set"}),
        ("SELECT a INTO #t FROM t", {"temp_table"}),
        ("EXEC dbo.other @p = 1", {"calls_procedure"}),
        ("EXEC @rc = [dbo].[other]", {"calls_procedure"}),
        ("INSERT INTO t EXEC dbo.p", {"calls_procedure"}),
        ("EXEC (@sql)", {"dynamic_sql"}),
        ("EXEC sp_executesql @sql", {"dynamic_sql"}),
        ("ALTER TABLE dbo.t ADD c INT", {"ddl"}),
        ("CREATE TABLE #t (a INT)", {"temp_table"}),
        ("GRANT SELECT ON dbo.t TO r", {"ddl"}),
        ("UPDATE t SET a = RAND()", {"random"}),
        ("UPDATE t SET k = NEWID()", {"random"}),
        ("UPDATE t SET who = SUSER_SNAME()", {"environment"}),
        ("UPDATE t SET d = SYSDATETIME()", {"clock"}),
        ("SELECT a FROM t FOR JSON PATH", {"json", "result_set"}),
        ("INSERT INTO t(a) OUTPUT inserted.id SELECT a FROM s", {"result_set"}),
        ("INSERT INTO t(a) OUTPUT inserted.id INTO @ids SELECT a FROM s", set()),
    ],
)
def test_construct_rules(body: str, expected: set[str]) -> None:
    assert kinds(body) == expected


def test_a_call_after_a_declare_without_semicolon_is_found() -> None:
    # WWI's DataLoadSimulation procedures write it this way; the splitter glues the two.
    body = "DECLARE @p int\n    EXEC [DataLoadSimulation].[GetRandomEmployeePerson] @p OUTPUT"
    assert "calls_procedure" in kinds(body)


def test_table_valued_parameters_are_flagged() -> None:
    header = "CREATE PROCEDURE p @rows dbo.RowList READONLY AS"
    assert "table_parameter" in kinds("INSERT INTO t SELECT a FROM @rows", header)


def test_execute_as_and_parenthesised_parameters_do_not_hide_the_body() -> None:
    a = analyze_sql(
        "CREATE PROCEDURE [WebApi].[DeleteCity](@CityID int, @n decimal(9, 2))\n"
        "WITH EXECUTE AS OWNER\nAS BEGIN\n\tDELETE Application.Cities\n"
        "\tWHERE CityID = @CityID\nEND",
        "p.sql",
    )
    assert a.name == "WebApi.DeleteCity"
    assert a.parameters == ["@CityID", "@n"]
    assert [s.kind for s in a.statements] == ["delete"]
    assert a.outputs == ["application.cities"]  # DELETE without FROM still names its target


def test_scope_reasons() -> None:
    def reason(body: str) -> str | None:
        return out_of_scope_reason(analyze_sql(f"CREATE PROCEDURE p AS BEGIN {body}; END", "p"))

    assert reason("UPDATE t SET a = 1") is None
    assert reason("UPDATE t SET a = RAND()").startswith("random at p:")  # type: ignore[union-attr]
    assert reason("SELECT a FROM t").startswith("result_set at")  # type: ignore[union-attr]
    assert reason("DECLARE @x int").startswith("no_outputs")  # type: ignore[union-attr]
    # A result set next to a table write is advisory: the table is still compared.
    assert reason("UPDATE t SET a = 1; SELECT a FROM t") is None


def test_advisory_constructs_do_not_change_routing() -> None:
    a = analyze_sql("CREATE PROCEDURE p AS BEGIN UPDATE t SET d = GETDATE(); SELECT 1; END", "p")
    assert {c.kind for c in a.constructs} == {"clock", "result_set"}
    assert start_tier(a, DEFAULT_TIERS) == 0


def test_existing_fixtures_keep_their_scope() -> None:
    legacy = {a.path: out_of_scope_reason(a) for a in analyze_directory(REPO / "fixtures/legacy")}
    assert [p for p, r in legacy.items() if r] == ["procedures/08_dynamic_region_report.sql"]
    assert not any(out_of_scope_reason(a) for a in analyze_directory(REPO / "fixtures" / "wwi"))


def test_wwi_oltp_triage() -> None:
    rows = triage(analyze_directory(OLTP))
    assert len(rows) == 135
    assert all(r.procedure.count(".") == 1 for r in rows)  # every header parsed
    assert summary(rows) == {
        IN_SCOPE: 59, "random": 25, "result_set": 20, "calls_procedure": 17,
        "dynamic_sql": 13, "no_outputs": 1,
    }  # fmt: skip
    assert blocker_counts(rows)["ddl"] == 2
    by_name = {r.procedure: r for r in rows}
    assert by_name["Integration.GetCityUpdates"].verdict == "result_set"
    assert by_name["WebApi.UpdateCityFromJson"].verdict == IN_SCOPE
    assert "json" in by_name["WebApi.UpdateCityFromJson"].hard
    assert "result_set" in by_name["WebApi.InsertCitiesFromJson"].advisory  # OUTPUT inserted.x
    assert by_name["DataLoadSimulation.PlaceSupplierOrders"].verdict == "calls_procedure"
    assert "table_parameter" in by_name["Website.InsertCustomerOrders"].hard
    assert (OLTP / "TRIAGE.md").read_text() == render(rows, "wwi_oltp")  # committed copy is current


def test_triage_escapes_names_from_legacy_files(tmp_path: Path) -> None:
    (tmp_path / "procedures").mkdir()
    (tmp_path / "procedures" / "a.sql").write_text(
        "CREATE PROCEDURE [dbo].[x|<b>y</b>] AS BEGIN UPDATE t SET a = 1; END"
    )
    text = render(triage(analyze_directory(tmp_path)), "t")
    assert "<b>" not in text and "x|" not in text


def test_triage_cli(tmp_path: Path) -> None:
    out = tmp_path / "triage.md"
    result = CliRunner().invoke(
        app, ["triage", str(REPO / "fixtures" / "legacy"), "--out", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert "7  in scope" in result.output and "1  dynamic_sql" in result.output
    assert out.read_text().startswith("# Triage: legacy")
