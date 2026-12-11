"""The hand-written reference dbt project compiles, builds and passes its tests in DuckDB.

On empty source tables this proves every model compiles and runs. On the sample seed it
proves each reference model returns exactly the rows the legacy procedure returns in SQL
Server (the same expected rows `test_fixture_mssql.py` checks).
"""

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest
from dbt.cli.main import dbtRunner

from tests.fixture_expected import EXPECTED, LEGACY_DIR, REFERENCE_DIR, REFERENCE_MODELS

# DuckDB equivalents of the source tables in fixtures/legacy/schema.sql. Written by hand:
# BIT must become BOOLEAN, which sqlglot's tsql -> duckdb DDL does not do (it emits BIT).
SOURCE_DDL = """
create schema dbo;
create schema rpt;
create table dbo.customers (
    customer_id integer primary key, first_name varchar, last_name varchar, email varchar,
    region varchar, signup_date date not null, is_active boolean not null);
create table dbo.products (
    product_id integer primary key, sku varchar not null, product_name varchar not null,
    category varchar, unit_price decimal(10, 2) not null, is_discontinued boolean not null);
create table dbo.orders (
    order_id integer primary key, customer_id integer, order_date date not null,
    status varchar not null, channel varchar(6), shipping_fee decimal(10, 2));
create table dbo.order_lines (
    order_line_id integer primary key, order_id integer not null, product_id integer,
    quantity integer not null, unit_price decimal(10, 2) not null, discount_pct decimal(5, 2));
create table dbo.returns (
    return_id integer primary key, order_line_id integer not null, return_date date not null,
    quantity integer not null, refund_amount decimal(10, 2));
create table rpt.dim_product (
    product_id integer primary key, sku varchar not null, product_name varchar not null,
    category varchar, list_price decimal(10, 2) not null, is_current boolean not null,
    last_action varchar not null);
"""


def _dbt(args: list[str], tmp_path: Path) -> Any:
    return dbtRunner().invoke(
        [
            *args,
            "--project-dir",
            str(REFERENCE_DIR),
            "--profiles-dir",
            str(REFERENCE_DIR),
            "--target-path",
            str(tmp_path / "target"),
            "--log-path",
            str(tmp_path / "logs"),
            "--quiet",
        ]
    )


@pytest.fixture
def duckdb_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = tmp_path / "reference.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute(SOURCE_DDL)
    monkeypatch.setenv("PARITY_DUCKDB_PATH", str(path))
    yield path


def _normalize(row: tuple[Any, ...]) -> tuple[Any, ...]:
    return tuple(Decimal(str(v)) if isinstance(v, float) else v for v in row)


def test_every_reference_model_exists() -> None:
    for table in REFERENCE_MODELS.values():
        assert (REFERENCE_DIR / "models" / "marts" / f"{table}.sql").is_file(), table


def test_parse(duckdb_path: Path, tmp_path: Path) -> None:
    result = _dbt(["parse"], tmp_path)
    assert result.success, result.exception


def test_build_on_empty_sources(duckdb_path: Path, tmp_path: Path) -> None:
    result = _dbt(["build"], tmp_path)
    assert result.success, result.exception


def test_build_on_sample_seed_matches_legacy(duckdb_path: Path, tmp_path: Path) -> None:
    with duckdb.connect(str(duckdb_path)) as con:
        con.execute((LEGACY_DIR / "sample_seed.sql").read_text())

    result = _dbt(["build"], tmp_path)
    assert result.success, result.exception

    # same config as dbt-duckdb, which keeps its connection open in this process
    with duckdb.connect(str(duckdb_path)) as con:
        for proc, table in REFERENCE_MODELS.items():
            _, columns, expected = EXPECTED[proc]
            rows = con.execute(f"select {', '.join(columns)} from main.{table}").fetchall()
            assert {_normalize(r) for r in rows} == expected, f"{table} differs from {proc}"
