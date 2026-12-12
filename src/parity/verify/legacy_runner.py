"""Run legacy procedures in the local SQL Server on a seed set and export their outputs.

Each runner owns one scratch database (created on enter, dropped on exit). Only the fixture
schema, seed rows and procedure files are executed; nothing else reaches the server.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from types import TracebackType
from typing import Any

from parity.verify.diff import TableData
from parity.verify.mssql import MssqlSettings, connect
from parity.verify.schema import Column, Table, split_batches
from parity.verify.seeds import SeedSet

# Plain or bracket-style names: letters, digits, `_` and inner spaces (`[ETL Cutoff]`).
_PART = r"[A-Za-z_][A-Za-z0-9_ ]*[A-Za-z0-9_]|[A-Za-z_]"
_NAME = re.compile(rf"^({_PART})(\.({_PART}))?$")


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
                table = self.tables[name]
                cols = ", ".join(f"[{c}]" for c in data.columns)
                marks = ", ".join(_mark(table.column(c)) for c in data.columns)
                sql = f"INSERT INTO {_quote(name)} ({cols}) VALUES ({marks})"
                explicit_identity = table.identity is not None and table.identity in data.columns
                convert = [_converter(table.column(c)) for c in data.columns]
                rows = [tuple(f(v) for f, v in zip(convert, r, strict=True)) for r in data.rows]
                try:
                    if explicit_identity:
                        self._cur.execute(f"SET IDENTITY_INSERT {_quote(name)} ON")
                    self._cur.executemany(sql, rows)
                    if explicit_identity:
                        self._cur.execute(f"SET IDENTITY_INSERT {_quote(name)} OFF")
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


def _datetime2(value: Any) -> Any:
    """pymssql sends datetime parameters at millisecond precision; send DATETIME2 values as
    exact text instead. Python's largest microsecond (.999999) stands for the type's maximum
    (.9999999), so `9999-12-31 23:59:59.9999999` sentinels survive the round trip."""
    if not isinstance(value, datetime):
        return value
    tail = "9" if value.microsecond == 999_999 else "0"
    return f"{value:%Y-%m-%d %H:%M:%S}.{value.microsecond:06d}{tail}"


def _hex(value: Any) -> Any:
    return value.hex() if isinstance(value, bytes) else value


def _converter(column: Column) -> Any:
    if column.type == "DATETIME2":
        return _datetime2
    if column.is_binary:
        return _hex
    return lambda v: v


def _mark(column: Column) -> str:
    """pymssql sends bytes as text, which SQL Server will not cast to binary implicitly."""
    return "CONVERT(VARBINARY(MAX), %s, 2)" if column.is_binary else "%s"


def _message(exc: BaseException) -> str:
    """First line of a driver error, without connection details."""
    args = getattr(exc, "args", ())
    if args and isinstance(args[0], tuple) and len(args[0]) > 1:  # pymssql: (code, bytes)
        code, raw = args[0][0], args[0][1]
        text = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
        return f"{code}: {text.splitlines()[0]}"
    return f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"
