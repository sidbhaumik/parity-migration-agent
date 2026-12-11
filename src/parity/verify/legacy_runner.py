"""Run legacy procedures in the local SQL Server on a seed set and export their outputs.

Each runner owns one scratch database (created on enter, dropped on exit). Only the fixture
schema, seed rows and procedure files are executed; nothing else reaches the server.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from types import TracebackType
from typing import Any

from parity.verify.diff import TableData
from parity.verify.mssql import MssqlSettings, connect
from parity.verify.schema import Table, split_batches
from parity.verify.seeds import SeedSet

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")


class LegacyRunError(RuntimeError):
    """A procedure or seed load failed in SQL Server."""


def _quote(qualified: str) -> str:
    if not _NAME.match(qualified):
        raise ValueError(f"not a plain table or procedure name: {qualified!r}")
    return ".".join(f"[{p}]" for p in qualified.split("."))


class LegacyRunner:
    def __init__(
        self, settings: MssqlSettings, schema_sql: str, tables: Mapping[str, Table]
    ) -> None:
        self.settings = settings
        self.schema_sql = schema_sql
        self.tables = dict(tables)
        self.database = f"parity_verify_{uuid.uuid4().hex[:12]}"
        self._conn: Any = None
        self._cur: Any = None

    # context management ---------------------------------------------------------------------

    def __enter__(self) -> LegacyRunner:
        self._conn = connect(self.settings)
        self._cur = self._conn.cursor()
        self._cur.execute(f"CREATE DATABASE [{self.database}]")
        self._cur.execute(f"USE [{self.database}]")
        for batch in split_batches(self.schema_sql):
            self._cur.execute(batch)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._cur is None:
            return
        try:
            self._cur.execute("USE master")
            self._cur.execute(
                f"ALTER DATABASE [{self.database}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
                f"DROP DATABASE [{self.database}]"
            )
        finally:
            self._conn.close()
            self._cur = self._conn = None

    # operations -----------------------------------------------------------------------------

    def install(self, procedure_sql: str) -> None:
        for batch in split_batches(procedure_sql):
            self._execute(batch, "installing procedure")

    def load(self, seed: SeedSet, only: Sequence[str] | None = None) -> None:
        """Empty every schema table (or just `only`) and insert the seed rows."""
        names = list(only) if only is not None else list(self.tables)
        for name in names:
            self._execute(f"DELETE FROM {_quote(name)}", f"clearing {name}")
            data = seed.tables.get(name)
            if data and data.rows:
                cols = ", ".join(f"[{c}]" for c in data.columns)
                marks = ", ".join("%s" for _ in data.columns)
                sql = f"INSERT INTO {_quote(name)} ({cols}) VALUES ({marks})"
                try:
                    self._cur.executemany(sql, [tuple(r) for r in data.rows])
                except Exception as exc:
                    raise LegacyRunError(
                        f"seed {seed.label}: loading {name} failed: {_message(exc)}"
                    ) from None

    def run(
        self, procedure: str, outputs: Sequence[str], params: Mapping[str, Any] | None = None
    ) -> dict[str, TableData]:
        """EXEC the procedure and SELECT each output table."""
        args = ", ".join(f"@{k} = %s" for k in (params or {}))
        sql = f"EXEC {_quote(procedure)} {args}".strip()
        try:
            self._cur.execute(sql, tuple((params or {}).values()) or None)
        except Exception as exc:
            raise LegacyRunError(f"{procedure} failed: {_message(exc)}") from None
        result: dict[str, TableData] = {}
        for table in outputs:
            self._execute(f"SELECT * FROM {_quote(table)}", f"reading {table}")
            columns = tuple(d[0] for d in self._cur.description)
            result[table] = TableData(columns=columns, rows=tuple(self._cur.fetchall()))
        return result

    def _execute(self, sql: str, what: str) -> None:
        try:
            self._cur.execute(sql)
        except Exception as exc:
            raise LegacyRunError(f"{what} failed: {_message(exc)}") from None


def _message(exc: BaseException) -> str:
    """First line of a driver error, without connection details."""
    args = getattr(exc, "args", ())
    if args and isinstance(args[0], tuple) and len(args[0]) > 1:  # pymssql: (code, bytes)
        code, raw = args[0][0], args[0][1]
        text = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
        return f"{code}: {text.splitlines()[0]}"
    return f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"
