"""Legacy fixture runs in SQL Server and every planted trap behaves as documented.

Run with: uv run pytest -q -m mssql (skips when the container is down).
"""

import re
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from tests.fixture_expected import EXPECTED, LEGACY_DIR, PROCEDURE_FILES

DB_NAME = "parity_fixture_test"
_GO = re.compile(r"^\s*GO\s*$", re.IGNORECASE | re.MULTILINE)

pytestmark = pytest.mark.mssql


def _batches(sql: str) -> list[str]:
    return [b for b in _GO.split(sql) if b.strip()]


def _normalize(row: tuple[Any, ...]) -> tuple[Any, ...]:
    return tuple(Decimal(str(v)) if isinstance(v, float) else v for v in row)


@pytest.fixture
def legacy_db(mssql_conn: Any) -> Iterator[Any]:
    """A fresh database with the fixture schema, sample seed and all procedures."""
    mssql_conn.autocommit(True)
    cur = mssql_conn.cursor()
    cur.execute(
        f"IF DB_ID('{DB_NAME}') IS NOT NULL BEGIN "
        f"ALTER DATABASE {DB_NAME} SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
        f"DROP DATABASE {DB_NAME}; END"
    )
    cur.execute(f"CREATE DATABASE {DB_NAME}")
    cur.execute(f"USE {DB_NAME}")
    for name in ("schema.sql", "sample_seed.sql"):
        for batch in _batches((LEGACY_DIR / name).read_text()):
            cur.execute(batch)
    for filename in PROCEDURE_FILES.values():
        for batch in _batches((LEGACY_DIR / "procedures" / filename).read_text()):
            cur.execute(batch)
    try:
        yield cur
    finally:
        cur.execute("USE master")
        cur.execute(
            f"ALTER DATABASE {DB_NAME} SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
            f"DROP DATABASE {DB_NAME}"
        )


def test_every_procedure_file_is_listed() -> None:
    on_disk = {p.name for p in (LEGACY_DIR / "procedures").glob("*.sql")}
    assert on_disk == set(PROCEDURE_FILES.values())


def test_procedures_run_and_match_expected(legacy_db: Any) -> None:
    cur = legacy_db
    for proc, (table, columns, expected) in EXPECTED.items():
        cur.execute(f"EXEC dbo.{proc}")
        cur.execute(f"SELECT {', '.join(columns)} FROM rpt.{table}")
        actual = {_normalize(r) for r in cur.fetchall()}
        assert actual == expected, f"{proc}: unexpected rows in rpt.{table}"


def test_procedures_are_rerunnable(legacy_db: Any) -> None:
    """Running every procedure twice gives the same output (MERGE is idempotent here)."""
    cur = legacy_db
    for proc in EXPECTED:
        cur.execute(f"EXEC dbo.{proc}")
    for proc, (table, columns, expected) in EXPECTED.items():
        cur.execute(f"EXEC dbo.{proc}")
        cur.execute(f"SELECT {', '.join(columns)} FROM rpt.{table}")
        actual = {_normalize(r) for r in cur.fetchall()}
        assert actual == expected, f"{proc}: second run changed rpt.{table}"


def test_dynamic_report_with_region_filter(legacy_db: Any) -> None:
    """The filter path compares with the CI collation: 'north' matches North/north /NORTH."""
    cur = legacy_db
    cur.execute("EXEC dbo.usp_dynamic_region_report @region = N'north', @top_n = 10")
    cur.execute("SELECT customer_id FROM rpt.region_report")
    assert {r[0] for r in cur.fetchall()} == {1, 2, 3}
