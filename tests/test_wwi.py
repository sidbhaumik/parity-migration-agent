"""The WideWorldImporters benchmark harness: real procedures the project did not write.

Unit tests run anywhere. Tests marked `mssql` run the procedures in SQL Server and check that
hand-written models verify and broken ones do not.
"""

import collections
import shutil
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from parity.analyze import analyze_sql
from parity.verify import (
    LegacyProject,
    SeedSet,
    TableData,
    diff_table,
    duckdb_ddl,
    load_legacy_project,
    model_name,
    parse_schema,
    run_legacy,
    verification_seed_sets,
    verify_project,
)
from parity.verify.config import LegacyConfig, SeedRow, TableRules, load_config
from parity.verify.diff import CompareRules
from parity.verify.legacy_runner import _datetime2, _quote
from parity.verify.mssql import MssqlSettings
from parity.verify.seeds import generate_seed_sets, harvest_datetimes, parse_datetime_literal
from parity.verify.verifier import LegacyFailure

REPO = Path(__file__).resolve().parent.parent
WWI = REPO / "fixtures" / "wwi"
HAND_MODELS = Path(__file__).parent / "wwi_models"
END_OF_TIME = datetime(9999, 12, 31, 23, 59, 59, 999_999)


@pytest.fixture(scope="module")
def wwi() -> LegacyProject:
    return load_legacy_project(WWI)


# --- schema ---------------------------------------------------------------------------------


def test_named_primary_keys_identity_and_types(wwi: LegacyProject) -> None:
    sale = wwi.tables["fact.sale"]
    assert sale.primary_key == ("Sale Key", "Invoice Date Key")
    assert sale.identity == "Sale Key"
    assert wwi.tables["integration.lineage"].primary_key == ("Lineage Key",)
    assert wwi.tables["integration.lineage"].identity is None  # a sequence default, not IDENTITY
    assert wwi.tables["dimension.city"].column("Valid To").is_datetime
    assert wwi.tables["dimension.employee"].column("Photo").is_binary
    assert "integration.etl cutoff" in wwi.tables


def test_duckdb_ddl_runs_for_the_wwi_schema(wwi: LegacyProject) -> None:
    con = duckdb.connect()
    con.execute(duckdb_ddl(wwi.tables.values()))
    con.execute('insert into "integration"."etl cutoff" values (?, ?)', ["City", END_OF_TIME])
    assert con.execute('select "Cutoff Time" from integration."etl cutoff"').fetchone() == (
        END_OF_TIME,
    )


def test_composite_key_without_sort_orders() -> None:
    t = parse_schema("CREATE TABLE a.b (x INT NOT NULL, y DATE NOT NULL, "
                     "CONSTRAINT pk PRIMARY KEY CLUSTERED (x ASC, y DESC));")["a.b"]  # fmt: skip
    assert t.primary_key == ("x", "y")
    assert 'PRIMARY KEY ("x", "y")' in duckdb_ddl([t])


# --- analyzer -------------------------------------------------------------------------------


def test_update_and_delete_through_an_alias_name_the_real_table() -> None:
    sql = """CREATE PROCEDURE p AS BEGIN
    WITH r AS (SELECT c.id, MIN(c.v) AS v FROM s.staging AS c GROUP BY c.id)
    UPDATE c SET c.v = r.v FROM d.dim AS c INNER JOIN r ON r.id = c.id;
    DELETE x FROM f.fact AS x WHERE x.id IN (SELECT id FROM s.staging);
    END"""
    a = analyze_sql(sql, "p.sql")
    assert a.outputs == ["d.dim", "f.fact"]  # not the alias, not the CTE's staging table
    assert a.inputs == ["d.dim", "f.fact", "s.staging"]


def test_wwi_outputs(wwi: LegacyProject) -> None:
    outputs = {a.name.split(".")[-1]: a.outputs for a in wwi.analyses}  # type: ignore[union-attr]
    assert outputs["MigrateStagedCityData"] == [
        "dimension.city", "integration.etl cutoff", "integration.lineage",
    ]  # fmt: skip
    assert "integration.sale_staging" in outputs["MigrateStagedSaleData"]  # updated in place


# --- naming ---------------------------------------------------------------------------------


def test_model_names(wwi: LegacyProject) -> None:
    assert model_name("integration.etl cutoff") == "etl_cutoff"
    assert model_name("rpt.loyalty_points") == "loyalty_points"
    city = next(a for a in wwi.analyses if a.name == "Integration.MigrateStagedCityData")
    assert wwi.models_for(city) == {
        "dimension.city": "city",  # written by one procedure
        "integration.etl cutoff": "migratestagedcitydata__etl_cutoff",  # written by several
        "integration.lineage": "migratestagedcitydata__lineage",
    }


def test_legacy_names_with_spaces_are_quoted_and_others_refused() -> None:
    assert _quote("integration.etl cutoff") == "[integration].[etl cutoff]"
    for bad in ("x; drop table y", "a]b", "a.b.c", " lead"):
        with pytest.raises(ValueError):
            _quote(bad)


# --- config ---------------------------------------------------------------------------------


def test_wwi_config(wwi: LegacyProject) -> None:
    cfg = wwi.config
    assert cfg.stateful_outputs
    assert cfg.table_rules("Dimension.City") == TableRules(ignore=["City Key"])
    assert len(cfg.seed_rows) == 6
    # The same seed label always picks the same parameters, in any list of seed sets.
    picks = cfg.parameter_values("Integration.GetLineageKey", "typical:0")
    assert picks == cfg.parameter_values("Integration.GetLineageKey", "typical:0")
    assert set(picks) == {"TableName", "NewCutoffTime"}
    assert cfg.dbt_vars("typical:0") == picks
    assert any("parameters" in line for line in cfg.describe())


def test_config_defaults_and_conflicting_vars(tmp_path: Path) -> None:
    assert load_config(tmp_path) == LegacyConfig()
    cfg = LegacyConfig(parameters={"a": {"N": [1]}, "b": {"N": [2]}})
    with pytest.raises(ValueError, match="different values"):
        cfg.dbt_vars("typical:0")


# --- diff rules -----------------------------------------------------------------------------


def test_declared_rules_ignore_and_presence_only() -> None:
    legacy = TableData(("id", "name", "loaded"), ((1, "a", datetime(2026, 1, 1)), (2, "b", None)))
    target = TableData(("id", "name", "loaded"), ((9, "a", datetime(2020, 5, 5)), (8, "b", None)))
    rules = TableRules(ignore=["id"], presence_only=["loaded"])
    common = {"seed_set": "t:0", "table": "x.y", "key": ["id"], "rules": CompareRules()}
    clean = diff_table(legacy, target, table_rules=rules, **common)  # type: ignore[arg-type]
    assert clean.clean
    assert any("not compared (declared): id" in r for r in clean.rules)
    assert not diff_table(legacy, target, **common).clean  # type: ignore[arg-type]
    wrong = TableData(("id", "name", "loaded"), ((1, "a", None), (2, "b", None)))
    assert not diff_table(legacy, wrong, table_rules=rules, **common).clean  # type: ignore[arg-type]


# --- seeds ----------------------------------------------------------------------------------


def test_datetime_literals() -> None:
    assert parse_datetime_literal("99991231 23:59:59.9999999") == END_OF_TIME
    assert parse_datetime_literal("2016-05-31 12:30:45.1234567") == datetime(
        2016, 5, 31, 12, 30, 45, 123456
    )
    assert parse_datetime_literal("City") is None
    assert END_OF_TIME in harvest_datetimes(["DECLARE @e datetime2 = '99991231 23:59:59.9999999';"])


def test_datetime2_values_are_sent_exactly() -> None:
    assert _datetime2(END_OF_TIME) == "9999-12-31 23:59:59.9999999"
    assert _datetime2(datetime(2020, 1, 2, 3, 4, 5, 123456)) == "2020-01-02 03:04:05.1234560"
    assert _datetime2("x") == "x"


def test_wwi_seed_declarations_hold_in_every_set(wwi: LegacyProject) -> None:
    sets = verification_seed_sets(wwi, (0,))
    names = {"City", "Customer", "Stock Item", "Sale", "Movement", "Transaction"}
    for s in sets:
        lineage = s.tables["integration.lineage"]
        if not lineage.rows:
            assert s.name == "empty"
            continue
        ti, ci = lineage.columns.index("Table Name"), lineage.columns.index("Data Load Completed")
        open_rows = {r[ti] for r in lineage.rows if r[ci] is None}
        if s.name == "trailing_spaces":  # declared rows use a collation variant here
            assert {f"{n.upper()} " for n in names} <= open_rows
        else:
            assert names <= open_rows, s.label
        staging = s.tables["integration.city_staging"]
        assert all(v is not None for r in staging.rows for v in r), s.label
        mv = s.tables["integration.movement_staging"]
        ids = [r[mv.columns.index("WWI Stock Item Transaction ID")] for r in mv.rows]
        assert len(ids) == len(set(ids)), s.label
    city = sets[0].tables["dimension.city"]
    assert END_OF_TIME in {r[city.columns.index("Valid To")] for r in city.rows}


def test_seed_rows_do_not_overwrite_each_other() -> None:
    tables = list(
        parse_schema("CREATE TABLE a.t (id INT PRIMARY KEY, n NVARCHAR(10) NULL);").values()
    )
    rows = [SeedRow(table="a.t", values={"n": v}) for v in ("x", "y", "z")]
    for s in generate_seed_sets(tables, {}, seed_rows=rows):
        values = [r[1] for r in s.tables["a.t"].rows]
        if values:
            expected = {"X ", "Y ", "Z "} if s.name == "trailing_spaces" else {"x", "y", "z"}
            assert expected <= set(values), s.name


def test_coercion_of_declared_values() -> None:
    from parity.verify.seeds import coerce

    t = parse_schema("CREATE TABLE a.t (id INT PRIMARY KEY, d DECIMAL(5,2), w DATETIME2);")["a.t"]
    assert coerce(t.column("d"), 1.5) == Decimal("1.5")
    assert coerce(t.column("w"), "2016-01-01") == datetime(2016, 1, 1)


# --- SQL Server -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def wwi_seeds(wwi: LegacyProject) -> list[SeedSet]:
    return verification_seed_sets(wwi, (0,))


@pytest.mark.mssql
def test_every_wwi_procedure_runs_on_every_seed_set(
    mssql_settings: MssqlSettings, wwi: LegacyProject, wwi_seeds: list[SeedSet]
) -> None:
    out = run_legacy(mssql_settings, wwi, wwi_seeds)
    failures = collections.Counter(
        proc for per in out.values() for proc, r in per.items() if isinstance(r, LegacyFailure)
    )
    assert not failures, failures
    typical = out["typical:0"]
    city = typical["Integration.MigrateStagedCityData"]["dimension.city"]  # type: ignore[index]
    seeded = wwi_seeds[0].tables["dimension.city"]
    assert len(city.rows) > len(seeded.rows)  # staged rows were added


@pytest.mark.mssql
def test_hand_written_models_verify_and_mutants_fail(
    mssql_settings: MssqlSettings, wwi: LegacyProject, wwi_seeds: list[SeedSet], tmp_path: Path
) -> None:
    from parity.tools.project import scaffold

    names = {"Integration.GetLineageKey", "Integration.MigrateStagedCityData"}
    want = [a for a in wwi.analyses if a.name in names]
    legacy = run_legacy(mssql_settings, wwi, wwi_seeds, want)
    originals = {p.name: p.read_text() for p in HAND_MODELS.glob("*.sql")}

    def statuses(tag: str, edits: dict[str, tuple[str, str]]) -> dict[str, str]:
        out = tmp_path / tag
        marts = scaffold(out, wwi.input_tables) / "marts"
        marts.mkdir()
        for name, text in originals.items():
            if name in edits:
                old, new = edits[name]
                assert old in text
                text = text.replace(old, new)
            (marts / name).write_text(text)
        results = verify_project(wwi, want, legacy, out, wwi_seeds, work_dir=out / ".w")
        shutil.rmtree(out / ".w", ignore_errors=True)
        return {r.procedure.split(".")[-1]: r.status for r in results}

    assert statuses("hand", {}) == {
        "GetLineageKey": "VERIFIED", "MigrateStagedCityData": "VERIFIED",
    }  # fmt: skip
    current = "c.\"Valid To\" = timestamp '9999-12-31 23:59:59.999999' and "
    exact = ("lower(rtrim(\"Table Name\")) = 'city'", "\"Table Name\" = 'City'")
    mutants = {
        # exact string match instead of SQL Server's case-insensitive, trailing-space-blind one
        "collation": ("city.sql", exact),
        # close off every matching dimension row, not only the current one
        "close_off": ("city.sql", (current, "")),
        # ignore the @TableName parameter
        "parameter": ("getlineagekey__lineage.sql", ("'{{ var(\"TableName\") }}'", "'City'")),
    }  # fmt: skip
    for tag, (file, edit) in mutants.items():
        got = statuses(tag, {file: edit})
        assert "MISMATCH" in got.values(), (tag, got)


# --- ties -----------------------------------------------------------------------------------


def test_unique_together_moves_clashing_start_times() -> None:
    tables = list(parse_schema(
        "CREATE TABLE d.dim (k INT PRIMARY KEY, id INT NOT NULL, vf DATETIME2 NOT NULL);"
    ).values())  # fmt: skip
    for s in generate_seed_sets(tables, {}, unique_together={"d.dim": [["id", "vf"]]}):
        rows = s.tables["d.dim"].rows
        assert len({(r[1], r[2]) for r in rows}) == len(rows), s.name


def test_wwi_dimensions_have_no_tied_versions(wwi: LegacyProject) -> None:
    for s in verification_seed_sets(wwi, (0, 1)):
        for table, groups in wwi.config.seed_unique_together.items():
            data = s.tables[table]
            idx = [data.columns.index(c) for c in groups[0]]
            keys = [tuple(r[i] for i in idx) for r in data.rows]
            assert len(keys) == len(set(keys)), (s.label, table)
    assert any("unique in dimension.city on" in n for n in wwi.config.describe())


def test_top_with_order_by_is_flagged_but_does_not_change_routing(wwi: LegacyProject) -> None:
    from parity.routing import DEFAULT_TIERS, start_tier

    sale = next(a for a in wwi.analyses if a.name == "Integration.MigrateStagedSaleData")
    assert [c.line for c in sale.constructs if c.kind == "top_order_by"] == [10, 19, 25, 31, 37, 43]
    city = next(a for a in wwi.analyses if a.name == "Integration.MigrateStagedCityData")
    assert {c.kind for c in city.constructs} == {"top_order_by", "clock"}
    assert start_tier(city, DEFAULT_TIERS) == 0  # advisory only
    plain = "CREATE PROCEDURE p AS BEGIN SELECT TOP 5 a FROM t; SELECT b FROM u ORDER BY b; END"
    assert {c.kind for c in analyze_sql(plain, "p.sql").constructs} == {"result_set"}
