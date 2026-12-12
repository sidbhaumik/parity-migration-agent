"""Table definitions parsed from the legacy T-SQL DDL, and their DuckDB equivalents."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from parity.analyze import transpile_sql

_GO = re.compile(r"^\s*GO\s*$", re.IGNORECASE | re.MULTILINE)
_INT_TYPES = frozenset({"INT", "BIGINT", "SMALLINT", "TINYINT"})
_STRING_TYPES = frozenset({"VARCHAR", "NVARCHAR", "CHAR", "NCHAR"})
_DECIMAL_TYPES = frozenset({"DECIMAL", "NUMERIC"})
_DATETIME_TYPES = frozenset({"DATETIME2", "DATETIME", "SMALLDATETIME"})
_BINARY_TYPES = frozenset({"VARBINARY", "BINARY"})


@dataclass(frozen=True)
class Column:
    name: str
    type: str  # upper-case T-SQL type name: INT, NVARCHAR, DECIMAL, DATE, BIT, ...
    nullable: bool
    length: int | None = None  # strings; None for MAX
    precision: int | None = None  # decimals
    scale: int | None = None
    type_sql: str = ""  # the declared T-SQL type, e.g. 'NVARCHAR(50)' ('' means `type`)

    @property
    def is_int(self) -> bool:
        return self.type in _INT_TYPES

    @property
    def is_string(self) -> bool:
        return self.type in _STRING_TYPES

    @property
    def is_unicode(self) -> bool:
        return self.type in {"NVARCHAR", "NCHAR"}

    @property
    def is_decimal(self) -> bool:
        return self.type in _DECIMAL_TYPES

    @property
    def is_date(self) -> bool:
        return self.type == "DATE"

    @property
    def is_bool(self) -> bool:
        return self.type == "BIT"

    @property
    def is_datetime(self) -> bool:
        return self.type in _DATETIME_TYPES

    @property
    def is_binary(self) -> bool:
        return self.type in _BINARY_TYPES


@dataclass(frozen=True)
class Table:
    schema: str
    name: str
    columns: tuple[Column, ...]
    primary_key: tuple[str, ...]
    ddl: str  # the CREATE TABLE statement, T-SQL
    identity: str | None = None  # the IDENTITY column, if any (seed loads set it explicitly)

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.name}"

    def column(self, name: str) -> Column:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(f"{self.qualified} has no column {name}")


def slug(name: str) -> str:
    """A dbt-safe name: lower case, anything but letters, digits and `_` replaced
    (`ETL Cutoff` -> `etl_cutoff`)."""
    return re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_") or "x"


def split_batches(sql: str) -> list[str]:
    """T-SQL script batches, split on `GO` lines."""
    return [b for b in _GO.split(sql) if b.strip()]


def _int_arg(node: exp.Expression) -> int | None:
    text = node.this.sql() if isinstance(node, exp.DataTypeParam) else node.sql()
    return int(text) if text.isdigit() else None


def _column(cd: exp.ColumnDef, pk: set[str]) -> Column:
    kind = cd.args["kind"]
    type_name = kind.this.name.upper()
    nullable = cd.name not in pk
    for c in cd.constraints:
        if isinstance(c.kind, exp.NotNullColumnConstraint):
            nullable = bool(c.kind.args.get("allow_null"))
        elif isinstance(c.kind, exp.PrimaryKeyColumnConstraint):
            nullable = False
    args = [_int_arg(a) for a in kind.expressions]
    length = precision = scale = None
    if type_name in _STRING_TYPES:
        length = args[0] if args else 1
    elif type_name in _DECIMAL_TYPES:
        precision = args[0] if args else 18
        scale = args[1] if len(args) > 1 else 0
    return Column(cd.name, type_name, nullable, length, precision, scale, kind.sql(dialect="tsql"))


def _constraint_primary_key(node: exp.Constraint) -> list[str] | None:
    """Columns of `CONSTRAINT name PRIMARY KEY [NON]CLUSTERED (a ASC, b ASC)`, else None."""
    if not any(isinstance(e, exp.PrimaryKeyColumnConstraint) for e in node.expressions):
        return None
    return [c.name for c in node.find_all(exp.Column)]


def _table(create: exp.Create) -> Table:
    schema_node = create.this
    tbl = schema_node.this
    defs = [e for e in schema_node.expressions if isinstance(e, exp.ColumnDef)]
    pk: list[str] = [
        cd.name
        for cd in defs
        if any(isinstance(c.kind, exp.PrimaryKeyColumnConstraint) for c in cd.constraints)
    ]
    for e in schema_node.expressions:  # table-level PRIMARY KEY (a, b)
        if isinstance(e, exp.PrimaryKey):
            pk = [c.name if isinstance(c, exp.Column) else c.this.name for c in e.expressions]
        elif isinstance(e, exp.Constraint) and (named := _constraint_primary_key(e)):
            pk = named
    pk_set = set(pk)
    return Table(
        schema=(tbl.db or "dbo").lower(),
        name=tbl.name.lower(),
        columns=tuple(_column(cd, pk_set) for cd in defs),
        primary_key=tuple(pk),
        ddl=create.sql(dialect="tsql"),
        identity=next(
            (
                cd.name
                for cd in defs
                if any(
                    isinstance(c.kind, exp.GeneratedAsIdentityColumnConstraint)
                    for c in cd.constraints
                )
            ),
            None,
        ),
    )


def parse_schema(sql: str) -> dict[str, Table]:
    """Every CREATE TABLE in the script, keyed by 'schema.table' (lower case)."""
    tables: dict[str, Table] = {}
    for batch in split_batches(sql):
        for stmt in sqlglot.parse(batch, read="tsql"):
            if isinstance(stmt, exp.Create) and stmt.kind == "TABLE":
                t = _table(stmt)
                tables[t.qualified] = t
    return tables


def infer_references(tables: Iterable[Table]) -> dict[tuple[str, str], str]:
    """(table, column) -> parent table, from naming: a column named like another table's
    single-column primary key refers to that table. The legacy DDL has no foreign keys."""
    tables = list(tables)
    owners: dict[str, str] = {}
    for t in tables:
        if len(t.primary_key) != 1:
            continue
        key = t.primary_key[0]
        stem = key.removesuffix("_id")
        named_after = t.name in {stem, f"{stem}s", f"{stem}es"}
        # Several tables may share a key name (a dimension keyed on its source's key): the
        # table named after the key owns it, otherwise the first one defined.
        if key not in owners or named_after:
            owners[key] = t.qualified
    refs: dict[tuple[str, str], str] = {}
    for t in tables:
        for c in t.columns:
            parent = owners.get(c.name)
            if parent and parent != t.qualified and c.is_int:
                refs[(t.qualified, c.name)] = parent
    return refs


def _bracket(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def plain_ddl(table: Table) -> str:
    """T-SQL CREATE TABLE with only names, types, nullability and a single-column primary
    key (`duckdb_ddl` adds composite keys, which sqlglot would give sort orders): no
    defaults, sequences, identity, constraint names, clustering or storage options, which
    only matter to SQL Server. Seed loads supply every value, keys included."""
    single = len(table.primary_key) == 1
    cols = []
    for c in table.columns:
        # DATETIME2(n) would become DuckDB's nanosecond TIMESTAMP(n), which ends in 2262;
        # plain TIMESTAMP (microseconds) holds the full 0001-9999 range.
        type_sql = c.type if c.is_datetime else (c.type_sql or c.type)
        text = f"{_bracket(c.name)} {type_sql} {'NULL' if c.nullable else 'NOT NULL'}"
        if single and c.name == table.primary_key[0]:
            text += " PRIMARY KEY"
        cols.append(text)
    return f"CREATE TABLE {_bracket(table.schema)}.{_bracket(table.name)} ({', '.join(cols)})"


def duckdb_ddl(tables: Iterable[Table]) -> str:
    """DuckDB DDL for the tables (schemas created first), via the Phase 2 transpiler."""
    tables = list(tables)
    parts = [f'create schema if not exists "{s}";' for s in sorted({t.schema for t in tables})]
    for t in tables:
        result = transpile_sql(plain_ddl(t))
        if result.duckdb is None:
            raise ValueError(f"cannot translate DDL for {t.qualified}: {result.reasons}")
        ddl = result.duckdb
        if len(t.primary_key) > 1:
            keys = ", ".join('"' + k.replace('"', '""') + '"' for k in t.primary_key)
            ddl = ddl[: ddl.rindex(")")] + f", PRIMARY KEY ({keys}))"
        parts.append(ddl + ";")
    return "\n".join(parts)
