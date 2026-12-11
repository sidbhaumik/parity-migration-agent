"""SQL Server connectivity. Run with: uv run pytest -q -m mssql"""

import pytest


@pytest.mark.mssql
def test_select_one(mssql_conn: object) -> None:
    cursor = mssql_conn.cursor()  # type: ignore[attr-defined]
    cursor.execute("SELECT 1")
    assert cursor.fetchone() == (1,)
