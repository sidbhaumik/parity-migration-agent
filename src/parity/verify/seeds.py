"""Seed datasets generated from the DDL, deterministic per seed number.

Nothing here knows the fixture. Keys are sequential, and columns named after another table's
key point at it (sometimes to a missing row, sometimes NULL). Columns that share a name with
the referenced table sometimes copy the parent's value. String values mix generic words with
string literals harvested from the procedures, so predicates such as `status <> 'cancelled'`
have rows on both sides. Edge-case sets are transformations of the typical set.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import sqlglot
from sqlglot import exp
from sqlglot.tokens import TokenType

from parity.analyze.splitter import tokenize
from parity.verify.schema import Column, Table, infer_references

Value = int | Decimal | str | date | bool | None
Row = tuple[Value, ...]

SEED_SET_NAMES = (
    "typical",
    "nulls",
    "duplicates",
    "empty",
    "boundary_dates",
    "extreme_numbers",
    "half_cents",
    "unicode",
    "trailing_spaces",
)
BOUNDARY_DATES = (
    date(1, 1, 1),
    date(1753, 1, 1),
    date(1899, 12, 31),
    date(1900, 1, 1),
    date(1999, 12, 31),
    date(2000, 2, 29),
    date(2024, 2, 29),
    date(2038, 1, 19),
    date(9999, 12, 31),
)
WORDS = ("amber", "birch", "cedar", "delta", "ember", "fjord", "garnet", "harbor", "indigo",
         "juniper", "kestrel", "lumen")  # fmt: skip
UNICODE_WORDS = ("Zoë", "José", "Ærøskøbing", "Łódź", "Straße", "Ğüneş", "日本語", "Привет",
                 "Ελλάδα", "naïve café", "Ñandú", "Øresund")  # fmt: skip

BASE_ROWS = 20
MAX_ROWS = 60
_TYPICAL_START = date(2018, 1, 1)
_TYPICAL_DAYS = 2556
_LITERAL = re.compile(r"^[A-Za-z][A-Za-z0-9_\-]*( [A-Za-z0-9_\-]+)?$")
_PREDICATE_TOKENS = frozenset(
    {TokenType.EQ, TokenType.NEQ, TokenType.LT, TokenType.GT, TokenType.LTE, TokenType.GTE,
     TokenType.LIKE, TokenType.IN}
)  # fmt: skip
_PREDICATE_WEIGHT = 5
_COMPARED_ROWS = 3  # rows per column guaranteed to hold each compared literal


@dataclass(frozen=True)
class SeedTable:
    columns: tuple[str, ...]
    rows: tuple[Row, ...]


@dataclass(frozen=True)
class SeedSet:
    name: str
    seed: int
    tables: dict[str, SeedTable]  # 'schema.table' -> rows

    @property
    def label(self) -> str:
        """Unique across seed numbers: 'typical:0', 'nulls:1', 'sample:0'."""
        return f"{self.name}:{self.seed}"


# --- literals -------------------------------------------------------------------------------


def harvest_literals(procedure_sqls: Iterable[str]) -> dict[str, int]:
    """String literals in the procedures -> weight (occurrences; comparisons count more).

    Only short word-like literals are kept: SQL text inside dynamic-SQL strings is not."""
    weights: dict[str, int] = {}
    for sql in procedure_sqls:
        tokens = tokenize(sql)
        for i, tok in enumerate(tokens):
            if tok.token_type not in {TokenType.STRING, TokenType.NATIONAL_STRING}:
                continue
            text = tok.text
            if len(text) > 30 or not _LITERAL.match(text):
                continue
            prev = tokens[i - 1].token_type if i else None
            weight = _PREDICATE_WEIGHT if prev in _PREDICATE_TOKENS else 1
            weights[text] = weights.get(text, 0) + weight
    return dict(sorted(weights.items()))


# --- helpers --------------------------------------------------------------------------------


def _type_max(col: Column) -> Decimal:
    assert col.precision is not None and col.scale is not None
    return Decimal(10) ** (col.precision - col.scale) - Decimal(1).scaleb(-col.scale)


def _decimal_cap(col: Column, ceiling: Decimal) -> Decimal:
    """Largest magnitude used for a decimal column: the type's max, capped at `ceiling`
    (and at 100 for narrow types such as DECIMAL(5, 2)), so sums of products of seed values
    stay inside the legacy output columns' precision."""
    assert col.precision is not None and col.scale is not None
    type_max = _type_max(col)
    if col.precision - col.scale <= 3:
        ceiling = min(ceiling, Decimal(100))
    return min(type_max, ceiling)


def _quantize(col: Column, value: Decimal) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-(col.scale or 0)))


def _fits(col: Column, value: Value) -> bool:
    if value is None:
        return col.nullable
    if col.is_string:
        assert isinstance(value, str)
        return (col.length is None or len(value) <= col.length) and (
            col.is_unicode or value.isascii()
        )
    if col.is_decimal:
        assert isinstance(value, Decimal)
        return abs(value) <= _type_max(col) and value == _quantize(col, value)
    return True


def _dependency_order(tables: Sequence[Table], refs: Mapping[tuple[str, str], str]) -> list[Table]:
    by_name = {t.qualified: t for t in tables}
    done: list[str] = []

    def visit(name: str, seen: frozenset[str]) -> None:
        if name in done or name in seen:
            return
        for (child, _), parent in refs.items():
            if child == name and parent in by_name:
                visit(parent, seen | {name})
        done.append(name)

    for t in tables:
        visit(t.qualified, frozenset())
    return [by_name[n] for n in done]


def _depth(
    name: str, refs: Mapping[tuple[str, str], str], seen: frozenset[str] = frozenset()
) -> int:
    parents = [p for (child, _), p in refs.items() if child == name and p not in seen]
    return 1 + max((_depth(p, refs, seen | {name}) for p in parents), default=-1)


# --- typical set ----------------------------------------------------------------------------


class _Typical:
    def __init__(self, tables: Sequence[Table], literals: Mapping[str, int], rng: random.Random):
        self.rng = rng
        self.literals = literals
        self.refs = infer_references(tables)
        self.order = _dependency_order(tables, self.refs)
        self.rows: dict[str, list[Row]] = {}
        self.pools: dict[tuple[str, str], list[Value]] = {}

    def build(self) -> dict[str, SeedTable]:
        for index, table in enumerate(self.order):
            self.rows[table.qualified] = self._table(index, table)
        return {
            t.qualified: SeedTable(tuple(c.name for c in t.columns), tuple(self.rows[t.qualified]))
            for t in self.order
        }

    def _parent_keys(self, parent: str) -> list[int]:
        parent_table = next(t for t in self.order if t.qualified == parent)
        i = [c.name for c in parent_table.columns].index(parent_table.primary_key[0])
        return [r[i] for r in self.rows[parent]]  # type: ignore[misc]

    def _table(self, index: int, table: Table) -> list[Row]:
        rng = self.rng
        pk = table.primary_key[0] if len(table.primary_key) == 1 else None
        fk = {c: p for (t, c), p in self.refs.items() if t == table.qualified}
        if pk and pk in fk:  # the key itself refers to a parent (a dimension of it)
            parents = self._parent_keys(fk[pk])
            keep = rng.sample(parents, k=max(1, len(parents) * 3 // 4))
            orphans = [max(parents, default=0) + 1 + i for i in range(max(1, len(keep) // 3))]
            keys: list[Value] = sorted(keep + orphans)
        else:
            n = min(BASE_ROWS * (1 + _depth(table.qualified, self.refs)), MAX_ROWS)
            keys = [(index + 1) * 100 + i for i in range(1, n + 1)]
        out = [list(self._row(table, pk, key, fk)) for key in keys]
        self._ensure_edge_references(table, pk, fk, out)
        self._ensure_compared_literals(table, pk, fk, out)
        return [tuple(r) for r in out]

    def _ensure_compared_literals(
        self, table: Table, pk: str | None, fk: Mapping[str, str], rows: list[list[Value]]
    ) -> None:
        """Literals the procedures compare against (e.g. `status <> 'cancelled'`) appear in at
        least `_COMPARED_ROWS` rows of every string column they fit, and only in rows whose
        references all resolve, so the predicate is exercised after the joins too."""
        compared = [k for k, w in self.literals.items() if w >= _PREDICATE_WEIGHT]
        if not compared or len(rows) < 2 * _COMPARED_ROWS:
            return
        names = [c.name for c in table.columns]
        parents = {c: set(self._parent_keys(p)) for c, p in fk.items() if c != pk}

        def joinable(row: list[Value]) -> bool:
            return all(row[names.index(c)] in keys for c, keys in parents.items())

        protected = set(table.primary_key) | set(fk)
        for col in table.columns:
            if not col.is_string or col.name in protected:
                continue
            i = names.index(col.name)
            for literal in compared:
                if not _fits(col, literal):
                    continue
                have = sum(r[i] == literal and joinable(r) for r in rows)
                spare = [r for r in rows if joinable(r) and r[i] not in compared]
                for r in self.rng.sample(spare, k=max(0, min(_COMPARED_ROWS - have, len(spare)))):
                    r[i] = literal

    def _ensure_edge_references(
        self, table: Table, pk: str | None, fk: Mapping[str, str], rows: list[list[Value]]
    ) -> None:
        """Every reference column gets at least one orphan, and one NULL when nullable."""
        if len(rows) < 4:
            return
        names = [c.name for c in table.columns]
        for col_name, parent in fk.items():
            if col_name == pk:
                continue
            i = names.index(col_name)
            parent_keys = set(self._parent_keys(parent))
            values = [r[i] for r in rows]
            if not any(v is not None and v not in parent_keys for v in values):
                rows[self.rng.randrange(len(rows))][i] = max(parent_keys, default=0) + 1
            if table.column(col_name).nullable and None not in [r[i] for r in rows]:
                candidates = [r for r in rows if r[i] in parent_keys]
                if candidates:
                    self.rng.choice(candidates)[i] = None

    def _row(self, table: Table, pk: str | None, key: Value, fk: Mapping[str, str]) -> Row:
        rng = self.rng
        values: dict[str, Value] = {}
        parent_row: tuple[Table, Row] | None = None
        for col in table.columns:
            if col.name == pk:
                values[col.name] = key
            elif col.name in fk:
                parent_keys = self._parent_keys(fk[col.name])
                r = rng.random()
                if col.nullable and r < 0.08:
                    values[col.name] = None
                elif r < 0.14 or not parent_keys:
                    values[col.name] = max(parent_keys, default=0) + 1 + rng.randint(0, 50)
                else:
                    values[col.name] = rng.choice(parent_keys)
            if col.name in fk and values[col.name] is not None and parent_row is None:
                parent_row = self._find_parent(fk[col.name], values[col.name])
        if pk in fk and parent_row is None:
            parent_row = self._find_parent(fk[pk], key)  # type: ignore[index]
        snapshot = pk in fk and parent_row is not None and rng.random() < 0.7
        if snapshot:  # a dimension/snapshot row that copies its parent
            values.update(self._snapshot(table, values, parent_row))  # type: ignore[arg-type]
        for col in table.columns:
            if col.name in values:
                continue
            values[col.name] = self._value(table, col, parent_row)
        return tuple(values[c.name] for c in table.columns)

    def _snapshot(
        self, table: Table, filled: Mapping[str, Value], parent: tuple[Table, Row]
    ) -> dict[str, Value]:
        """Copy the parent's values into same-named columns, then strings and decimals into
        unmatched columns of exactly the same type (e.g. list_price <- unit_price)."""
        ptable, prow = parent
        pvals = {pc.name: (pc, prow[i]) for i, pc in enumerate(ptable.columns)}
        used: set[str] = set(filled)
        out: dict[str, Value] = {}
        todo = [c for c in table.columns if c.name not in filled]
        for col in todo:
            if col.name in pvals and _fits(col, pvals[col.name][1]):
                out[col.name] = pvals[col.name][1]
                used.add(col.name)
        for col in todo:
            if col.name in out or not (col.is_string or col.is_decimal):
                continue
            for name, (pc, value) in pvals.items():
                same = (pc.type, pc.length, pc.precision, pc.scale) == (
                    col.type,
                    col.length,
                    col.precision,
                    col.scale,
                )
                if name not in used and same and _fits(col, value):
                    out[col.name] = value
                    used.add(name)
                    break
        return out

    def _find_parent(self, parent: str, key: Value) -> tuple[Table, Row] | None:
        parent_table = next(t for t in self.order if t.qualified == parent)
        i = [c.name for c in parent_table.columns].index(parent_table.primary_key[0])
        for row in self.rows[parent]:
            if row[i] == key:
                return parent_table, row
        return None

    def _value(self, table: Table, col: Column, parent: tuple[Table, Row] | None) -> Value:
        rng = self.rng
        if parent is not None and rng.random() < 0.6:  # mirror a same-named parent column
            ptable, prow = parent
            for i, pc in enumerate(ptable.columns):
                if pc.name == col.name and pc.type == col.type and _fits(col, prow[i]):
                    return prow[i]
        if col.nullable and rng.random() < 0.1:
            return None
        if col.is_bool:
            return rng.random() < 0.5
        if col.is_int:
            return rng.randint(1, 12)
        if col.is_date:
            return _TYPICAL_START + timedelta(days=rng.randint(0, _TYPICAL_DAYS))
        if col.is_decimal or col.is_string:
            return rng.choice(self._pool(table, col))
        raise ValueError(f"unsupported column type {col.type} for {table.qualified}.{col.name}")

    def _pool(self, table: Table, col: Column) -> list[Value]:
        """A small per-column pool, so values repeat (groups, ties, unchanged MERGE rows)."""
        key = (table.qualified, col.name)
        if key in self.pools:
            return self.pools[key]
        rng = self.rng
        pool: list[Value]
        if col.is_decimal:
            cap = _decimal_cap(col, Decimal(500))
            cents = int(cap * 100)
            pool = [_quantize(col, Decimal(rng.randint(1, cents)) / 100) for _ in range(8)]
        else:
            words = [w[: col.length] for w in rng.sample(WORDS, 4)]
            fitting = {k: v for k, v in self.literals.items() if _fits(col, k)}
            lits: list[Value] = []
            if fitting:
                lits = rng.choices(list(fitting), weights=list(fitting.values()), k=4)
            pool = [*words, *lits]
        self.pools[key] = pool
        return pool


# --- edge-case transformations --------------------------------------------------------------

Transform = Callable[[Table, Column, Value, random.Random], Value]


def _protected(table: Table, refs: Mapping[tuple[str, str], str]) -> set[str]:
    return set(table.primary_key) | {c for (t, c) in refs if t == table.qualified}


def _map(
    typical: Mapping[str, SeedTable],
    tables: Mapping[str, Table],
    rng: random.Random,
    fn: Transform,
    protect_refs: bool = True,
) -> dict[str, SeedTable]:
    refs = infer_references(tables.values())
    out: dict[str, SeedTable] = {}
    for name, data in typical.items():
        table = tables[name]
        keep = _protected(table, refs) if protect_refs else set(table.primary_key)
        rows = []
        for row in data.rows:
            new = []
            for col, value in zip(table.columns, row, strict=True):
                if col.name in keep:
                    new.append(value)
                    continue
                candidate = fn(table, col, value, rng)
                new.append(candidate if _fits(col, candidate) else value)
            rows.append(tuple(new))
        out[name] = SeedTable(data.columns, tuple(rows))
    return out


def _nulls(table: Table, col: Column, value: Value, rng: random.Random) -> Value:
    return None if col.nullable and rng.random() < 0.5 else value


def _boundary_dates(table: Table, col: Column, value: Value, rng: random.Random) -> Value:
    return rng.choice(BOUNDARY_DATES) if col.is_date and value is not None else value


def _extreme_numbers(table: Table, col: Column, value: Value, rng: random.Random) -> Value:
    if value is None or rng.random() > 0.8:
        return value
    if col.is_decimal:
        cap = _decimal_cap(col, Decimal("99999.99"))
        fixed = ["0", "0.01", "-0.01", "0.05", "0.15", "1.05", "112.05"]
        candidates = [*(Decimal(v) for v in fixed), cap, -cap, cap / 3]
        return _quantize(col, rng.choice([c for c in candidates if abs(c) <= cap]))
    if col.is_int:
        return rng.choice([0, 1, -1, 2, 7, 500, -500])
    return value


def _half_cents(table: Table, col: Column, value: Value, rng: random.Random) -> Value:
    """Values whose products and halves land exactly on half units: odd cents times an odd
    count at a 50% rate is x.xx5, where exact-decimal and floating-point rounding disagree."""
    if value is None:
        return value
    if col.is_decimal and (col.scale or 0) >= 2:
        assert col.precision is not None and col.scale is not None
        if col.precision - col.scale <= 3:  # narrow: percentages and rates
            return _quantize(col, rng.choice([Decimal(0), Decimal(50), Decimal(50)]))
        return _quantize(col, Decimal(rng.randrange(0, 20000) * 2 + 1) / 100)
    if col.is_int:
        return rng.choice([1, 1, 3, 2])
    return value


def _unicode(table: Table, col: Column, value: Value, rng: random.Random) -> Value:
    if col.is_unicode and value is not None and rng.random() < 0.7:
        return rng.choice(UNICODE_WORDS)[: col.length]
    return value


def _spaces_and_case(compared: Iterable[str]) -> Transform:
    """Case and padding variants of every string. Literals the procedures compare against
    rarely get a leading space: SQL Server's collation ignores case and trailing spaces but
    not leading ones, so case/trailing variants are the ones that tell translations apart."""
    folded = {c.lower() for c in compared}

    def transform(table: Table, col: Column, value: Value, rng: random.Random) -> Value:
        if not col.is_string or value is None:
            return value
        assert isinstance(value, str)
        case = rng.choice([str.upper, str.lower, str.title, str.swapcase, str])
        lead_p = 0.2 if value.strip().lower() in folded else 0.5
        lead = " " if rng.random() < lead_p else ""
        trail = " " * rng.choice([0, 1, 1, 2])
        core = case(value)
        room = (col.length or len(core) + 3) - len(lead) - len(trail)
        return lead + core[: max(room, 1)] + trail

    return transform


def _duplicates(
    typical: Mapping[str, SeedTable], tables: Mapping[str, Table], rng: random.Random
) -> dict[str, SeedTable]:
    """Duplicate values: low-cardinality strings and counts (big groups, ranking ties), and
    rows that repeat every non-key value of an earlier row."""
    refs = infer_references(tables.values())
    out: dict[str, SeedTable] = {}
    for name, data in typical.items():
        table = tables[name]
        keep = _protected(table, refs)
        key_idx = [i for i, c in enumerate(table.columns) if c.name in table.primary_key]
        rows = [list(r) for r in data.rows]
        for j, col in enumerate(table.columns):
            if col.name in keep:
                continue
            if col.is_string:
                distinct = sorted({r[j] for r in rows if r[j] is not None}, key=str)[:2]
                for r in rows:
                    if r[j] is not None and distinct:
                        r[j] = rng.choice(distinct)
            elif col.is_int:
                for r in rows:
                    if r[j] is not None:
                        r[j] = rng.choice([1, 2])
        for i in range(1, len(rows)):
            if rng.random() < 0.3:
                src = rows[rng.randrange(i)]
                rows[i] = [rows[i][j] if j in key_idx else src[j] for j in range(len(src))]
        out[name] = SeedTable(data.columns, tuple(tuple(r) for r in rows))
    return _clone_busiest_parents(out, tables, refs)


def _clone_busiest_parents(
    data: dict[str, SeedTable],
    tables: Mapping[str, Table],
    refs: Mapping[tuple[str, str], str],
    clones: int = 2,
) -> dict[str, SeedTable]:
    """Duplicate entities: copy the parents with the most children under new keys, with
    copies of their children. Each clone's aggregates tie exactly with its original, and the
    busiest parents are the likeliest to rank first, so ties reach the top of rankings."""
    rows = {n: [list(r) for r in t.rows] for n, t in data.items()}
    for parent in [n for n in tables if n in rows]:
        ptable = tables[parent]
        if len(ptable.primary_key) != 1 or not ptable.column(ptable.primary_key[0]).is_int:
            continue
        pk_i = [c.name for c in ptable.columns].index(ptable.primary_key[0])
        children = [(t, c) for (t, c), p in refs.items() if p == parent and t in rows]
        if not children or not rows[parent]:
            continue
        counts: dict[Value, int] = {}
        for t, c in children:
            ci = [col.name for col in tables[t].columns].index(c)
            for r in rows[t]:
                counts[r[ci]] = counts.get(r[ci], 0) + 1
        busiest = sorted(rows[parent], key=lambda r: (-counts.get(r[pk_i], 0), str(r[pk_i])))
        used = [r[pk_i] for r in rows[parent]] + [k for k in counts if k is not None]
        next_key = max(int(k) for k in used) + 1  # type: ignore[arg-type]  # past orphans too
        for original in busiest[:clones]:
            new_key = next_key
            next_key += 1
            rows[parent].append([new_key if j == pk_i else v for j, v in enumerate(original)])
            for t, c in children:
                table = tables[t]
                names = [col.name for col in table.columns]
                ci = names.index(c)
                child_pk = table.primary_key[0] if len(table.primary_key) == 1 else None
                ki = names.index(child_pk) if child_pk else None
                for r in [r for r in rows[t] if r[ci] == original[pk_i]]:
                    copy = list(r)
                    copy[ci] = new_key
                    if ki is not None and ki != ci:
                        copy[ki] = max(int(x[ki]) for x in rows[t]) + 1  # type: ignore[arg-type]
                    rows[t].append(copy)
    return {n: SeedTable(data[n].columns, tuple(tuple(r) for r in rs)) for n, rs in rows.items()}


# --- public API -----------------------------------------------------------------------------


def _rng(name: str, seed: int) -> random.Random:
    return random.Random(f"parity:{name}:{seed}")


def generate_seed_sets(
    tables: Sequence[Table],
    literals: Mapping[str, int],
    seed: int = 0,
    names: Sequence[str] = SEED_SET_NAMES,
) -> list[SeedSet]:
    """The typical set and its edge-case variants for the given input tables."""
    by_name = {t.qualified: t for t in tables}
    compared = [k for k, w in literals.items() if w >= _PREDICATE_WEIGHT]
    typical = _Typical(tables, literals, _rng("typical", seed)).build()
    typical = {t.qualified: typical[t.qualified] for t in tables}  # caller's table order
    builders: dict[str, Callable[[random.Random], dict[str, SeedTable]]] = {
        "typical": lambda rng: typical,
        "nulls": lambda rng: _map(typical, by_name, rng, _nulls, protect_refs=False),
        "duplicates": lambda rng: _duplicates(typical, by_name, rng),
        "empty": lambda rng: {k: SeedTable(v.columns, ()) for k, v in typical.items()},
        "boundary_dates": lambda rng: _map(typical, by_name, rng, _boundary_dates),
        "extreme_numbers": lambda rng: _map(typical, by_name, rng, _extreme_numbers),
        "half_cents": lambda rng: _map(typical, by_name, rng, _half_cents),
        "unicode": lambda rng: _map(typical, by_name, rng, _unicode),
        "trailing_spaces": lambda rng: _map(typical, by_name, rng, _spaces_and_case(compared)),
    }
    return [SeedSet(n, seed, builders[n](_rng(n, seed))) for n in names]


def _literal_value(node: exp.Expression, col: Column) -> Value:
    if isinstance(node, exp.Null):
        return None
    if isinstance(node, exp.Neg):
        inner = _literal_value(node.this, col)
        assert isinstance(inner, int | Decimal)
        return -inner
    if isinstance(node, exp.Boolean):
        return bool(node.this)
    if not isinstance(node, exp.Literal):
        raise ValueError(f"unsupported seed value {node.sql()} for {col.name}")
    text = node.this
    if col.is_bool:
        return text not in {"0", "false", "FALSE"}
    if col.is_int:
        return int(text)
    if col.is_decimal:
        return Decimal(text)
    if col.is_date:
        return date.fromisoformat(text)
    return text


def load_sql_seed(sql: str, tables: Sequence[Table], name: str = "sample") -> SeedSet:
    """A seed set from a script of `INSERT ... VALUES` statements (e.g. sample_seed.sql)."""
    by_name = {t.qualified: t for t in tables}
    rows: dict[str, list[Row]] = {t.qualified: [] for t in tables}
    for stmt in sqlglot.parse(sql, read="tsql"):
        if not isinstance(stmt, exp.Insert):
            continue
        target = stmt.this
        tbl = target.this if isinstance(target, exp.Schema) else target
        qualified = f"{(tbl.db or 'dbo').lower()}.{tbl.name.lower()}"
        if qualified not in by_name:
            continue
        table = by_name[qualified]
        cols = (
            [c.name for c in target.expressions]
            if isinstance(target, exp.Schema)
            else [c.name for c in table.columns]
        )
        values = stmt.expression
        for tup in values.expressions:
            given = dict(zip(cols, tup.expressions, strict=True))
            rows[qualified].append(
                tuple(
                    _literal_value(given[c.name], c) if c.name in given else None
                    for c in table.columns
                )
            )
    return SeedSet(
        name,
        0,
        {
            q: SeedTable(tuple(c.name for c in by_name[q].columns), tuple(r))
            for q, r in rows.items()
        },
    )
