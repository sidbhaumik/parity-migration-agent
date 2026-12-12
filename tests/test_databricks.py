"""Phase 9: the Databricks port, guard, loader and cleanup, with fakes. No network.

The live check is marked `databricks` and runs only when PARITY_DATABRICKS_PROFILE,
PARITY_DATABRICKS_WAREHOUSE and PARITY_DATABRICKS_CATALOG are set.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("dbt.adapters.databricks")

from parity.verify import load_legacy_project  # noqa: E402
from parity.verify.databricks import (  # noqa: E402
    Connection,
    DatabricksSettings,
    PortError,
    ScratchSchemas,
    Warehouse,
    databricks_type,
    port_model,
    profiles_yml,
    sql_literal,
)
from parity.verify.schema import Column  # noqa: E402
from parity.verify_target import render_target_markdown, verify_on_databricks  # noqa: E402
from tests.fixture_expected import LEGACY_DIR, REFERENCE_DIR  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
SAMPLE_MODELS = REPO / "docs" / "sample" / "models"
TOKEN = "dapi-canary-token-0042"


@pytest.fixture(scope="module")
def project():
    return load_legacy_project(LEGACY_DIR)


# --- port -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path", sorted(p.relative_to(SAMPLE_MODELS).as_posix() for p in SAMPLE_MODELS.rglob("*.sql"))
)
def test_sample_models_port_or_fail_for_a_stated_reason(path: str) -> None:
    src = (SAMPLE_MODELS / path).read_text()
    if path == "marts/loyalty_points.sql":  # uses DuckDB's hugeint
        with pytest.raises(PortError, match="INT128"):
            port_model(src)
        return
    out = port_model(src)
    for call in ("ref(", "source("):
        assert src.count(call) == out.count(call)


def test_reference_models_port() -> None:
    for p in sorted((REFERENCE_DIR / "models").rglob("*.sql")):
        port_model(p.read_text())


def test_port_keeps_config_and_translates_dialect() -> None:
    src = (
        "{{ config(materialized='table') }}\nselect a // 2 as h, list_value(1, 2) as l, "
        "x::varchar as s from {{ ref('stg_x') }}"
    )
    out = port_model(src)
    assert out.startswith("{{ config(materialized='table') }}\n")
    assert "{{ ref('stg_x') }}" in out
    assert "DIV" in out and "ARRAY(1, 2)" in out and "CAST(x AS STRING)" in out


# --- guard ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "select secret('scope', 'key') as s from {{ ref('a') }}",
        "select * from read_files('/Volumes/x/y')",
        "select * from read_csv('/etc/passwd')",
        "select ai_query('endpoint', name) from {{ ref('a') }}",
        "select http_request('GET', 'https://x') as r",
        "select java_method('java.lang.Runtime', 'getRuntime') as r",
        "select current_user() as u",
        "select * from samples.tpch.orders",
        "select * from finance_prod.ledger",
        "select * from orders",  # not a ref, source or CTE
        "select 1; drop table x",
        "drop schema workspace.default cascade",
        "insert into t select 1",
        "with a as (select * from other.t) select * from a",
    ],
)
def test_guard_refuses(sql: str) -> None:
    with pytest.raises(PortError):
        port_model(sql)


def test_guard_allows_ctes_and_inputs() -> None:
    port_model(
        "with a as (select * from {{ source('legacy', 'orders') }}), b as (select * "
        "from a) select upper(x) from b join {{ ref('c') }} using (id)"
    )


# --- loader ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "column", "expected"),
    [
        (None, Column("x", "INT", True), "CAST(NULL AS INT)"),
        (7, Column("x", "INT", True), "CAST(7 AS INT)"),
        (
            Decimal("1.50"),
            Column("x", "DECIMAL", True, precision=12, scale=2),
            "CAST(1.50 AS DECIMAL(12, 2))",
        ),
        (True, Column("x", "BIT", True), "TRUE"),
        (0, Column("x", "BIT", True), "FALSE"),
        (date(2024, 2, 29), Column("x", "DATE", True), "DATE'2024-02-29'"),
        (
            datetime(2024, 1, 2, 3, 4, 5),
            Column("x", "DATETIME2", True),
            "TIMESTAMP_NTZ'2024-01-02 03:04:05'",
        ),
        ("O'Brien", Column("x", "NVARCHAR", True), "'O\\'Brien'"),
        ("a\\b", Column("x", "NVARCHAR", True), "'a\\\\b'"),
        ("ß ẞ  ", Column("x", "NVARCHAR", True), "'ß ẞ  '"),
    ],
)
def test_sql_literal(value: Any, column: Column, expected: str) -> None:
    assert sql_literal(value, column) == expected


def test_types() -> None:
    assert databricks_type(Column("x", "TINYINT", True)) == "SMALLINT"
    assert databricks_type(Column("x", "NVARCHAR", True, length=10)) == "STRING"
    with pytest.raises(ValueError):
        databricks_type(Column("x", "GEOGRAPHY", True))


# --- settings, credentials, schemas ---------------------------------------------------------


def test_settings_validate() -> None:
    DatabricksSettings("p", "0123456789abcdef", "workspace")
    for bad in [
        ("", "0123456789abcdef", "w"),
        ("p", "x; drop", "w"),
        ("p", "0123456789abcdef", "w.x"),
        ("p", "0123456789abcdef", "`w`"),
    ]:
        with pytest.raises(ValueError):
            DatabricksSettings(*bad)


def test_connection_hides_the_token() -> None:
    c = Connection("h.cloud.databricks.com", "/sql/1.0/warehouses/abc", TOKEN)
    assert TOKEN not in repr(c)
    assert c.scrub(f"error with {TOKEN} inside") == "error with <token> inside"
    assert TOKEN not in profiles_yml("workspace", "parity_x_models")
    assert "env_var('PARITY_DBX_TOKEN')" in profiles_yml("workspace", "parity_x_models")


def test_scratch_schema_names() -> None:
    s = ScratchSchemas.new(["dbo", "rpt", "dbo"], now=datetime(2026, 12, 12, 1, 2, 3))
    assert s.prefix.startswith("parity_20261212010203_")
    assert s.all == [f"{s.prefix}_dbo", f"{s.prefix}_rpt", f"{s.prefix}_models"]
    assert ScratchSchemas.new(["dbo"]).prefix != ScratchSchemas.new(["dbo"]).prefix


class FakeCursor:
    def __init__(self, db: FakeDB) -> None:
        self.db = db
        self.description: Any = None

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *a: object) -> None:
        pass

    def execute(self, sql: str) -> None:
        self.db.statements.append(sql)
        if any(f in sql for f in self.db.fail_on):
            raise RuntimeError("warehouse error")

    def fetchall(self) -> list[Any]:
        return []


class FakeDB:
    def __init__(self, fail_on: tuple[str, ...] = ()) -> None:
        self.statements: list[str] = []
        self.fail_on = fail_on
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def close(self) -> None:
        self.closed = True


def _warehouse(db: FakeDB) -> Warehouse:
    conn = Connection("h", "/sql/1.0/warehouses/abc", TOKEN)
    return Warehouse(conn, "workspace", connect=lambda **kw: db)


def test_warehouse_creates_and_drops_only_its_own_schemas() -> None:
    db = FakeDB()
    with _warehouse(db) as wh:
        wh.create_schema("parity_1_dbo")
        wh.create_schema("parity_1_models")
        with pytest.raises(ValueError):
            wh.create_schema("default")
        with pytest.raises(ValueError):
            wh.create_schema("parity_1`; drop")
        assert wh.drop_created() == []
    drops = [s for s in db.statements if s.startswith("DROP")]
    assert drops == [
        "DROP SCHEMA IF EXISTS `workspace`.`parity_1_models` CASCADE",
        "DROP SCHEMA IF EXISTS `workspace`.`parity_1_dbo` CASCADE",
    ]
    assert db.statements[0] == "CREATE SCHEMA `workspace`.`parity_1_dbo`"
    assert db.closed


def test_verify_drops_schemas_even_when_dbt_fails(tmp_path: Path, project) -> None:
    run_dir = tmp_path / "run"
    (run_dir / "models").mkdir(parents=True)
    for p in SAMPLE_MODELS.rglob("*"):
        if p.is_file():
            dst = run_dir / "models" / p.relative_to(SAMPLE_MODELS)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.read_bytes())
    (run_dir / "migration.json").write_text((REPO / "docs/sample/migration.json").read_text())

    db = FakeDB()

    def boom(args: list[str]) -> Any:
        assert os.environ.get("PARITY_DBX_TOKEN") == TOKEN  # only while dbt runs
        raise RuntimeError(f"dbt exploded near {TOKEN}")

    settings = DatabricksSettings("p", "0123456789abcdef", "workspace")
    with pytest.raises(RuntimeError):
        verify_on_databricks(
            run_dir,
            LEGACY_DIR,
            settings,
            quick=True,
            legacy_fn=lambda *a: {},
            warehouse_factory=lambda: _warehouse(db),
            dbt=boom,
        )
    creates = [s for s in db.statements if s.startswith("CREATE SCHEMA")]
    drops = [s for s in db.statements if s.startswith("DROP SCHEMA")]
    assert len(creates) == 3 and len(drops) == 3
    assert "PARITY_DBX_TOKEN" not in os.environ
    ported = run_dir / ".parity" / "databricks" / "project"
    assert not (ported / "models/marts/loyalty_points.sql").exists()
    text = "".join(p.read_text() for p in ported.rglob("*") if p.is_file())
    assert TOKEN not in text and "0123456789abcdef" not in text


def test_not_portable_procedures_are_reported(tmp_path: Path, project) -> None:
    run_dir = tmp_path / "run"
    (run_dir / "models").mkdir(parents=True)
    for p in SAMPLE_MODELS.rglob("*"):
        if p.is_file():
            dst = run_dir / "models" / p.relative_to(SAMPLE_MODELS)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.read_bytes())
    report = json.loads((REPO / "docs/sample/migration.json").read_text())
    for proc in report["procedures"]:  # only 07 left VERIFIED: nothing to run on Databricks
        if not proc["migration"]["procedure"].endswith("loyalty_points"):
            proc["migration"]["status"] = "MISMATCH"
    (run_dir / "migration.json").write_text(json.dumps(report))
    settings = DatabricksSettings("p", "0123456789abcdef", "workspace")
    r = verify_on_databricks(
        run_dir,
        LEGACY_DIR,
        settings,
        quick=True,
        legacy_fn=lambda *a: pytest.fail("no legacy run needed"),
    )
    assert r.not_portable == {"dbo.usp_compute_loyalty_points": ["loyalty_points"]}
    assert r.counts()["NOT_PORTABLE"] == 1 and r.results == [] and r.schemas_created == []
    assert "marts/loyalty_points.sql" in r.port_errors
    md = render_target_markdown(r)
    assert "| NOT_PORTABLE |" in md and "INT128" in md


# --- live -----------------------------------------------------------------------------------


def _copy_sample(run_dir: Path) -> None:
    for p in SAMPLE_MODELS.rglob("*"):
        if p.is_file():
            dst = run_dir / "models" / p.relative_to(SAMPLE_MODELS)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.read_bytes())
    (run_dir / "migration.json").write_text((REPO / "docs/sample/migration.json").read_text())


@pytest.mark.databricks
@pytest.mark.mssql
def test_live_quick_verification(tmp_path: Path) -> None:
    """Billed warehouse time (a few minutes). Needs SQL Server too."""
    profile = os.environ.get("PARITY_DATABRICKS_PROFILE")
    warehouse = os.environ.get("PARITY_DATABRICKS_WAREHOUSE")
    catalog = os.environ.get("PARITY_DATABRICKS_CATALOG")
    if not (profile and warehouse and catalog):
        pytest.skip("set PARITY_DATABRICKS_PROFILE, _WAREHOUSE and _CATALOG to run")
    run_dir = tmp_path / "run"
    _copy_sample(run_dir)
    r = verify_on_databricks(
        run_dir, LEGACY_DIR, DatabricksSettings(profile, warehouse, catalog), quick=True
    )
    assert r.schemas_left == []
    assert r.counts()["VERIFIED"] >= 1
