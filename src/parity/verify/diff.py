"""Compare a legacy output table with its dbt counterpart under declared rules.

The comparison is strict by default: numbers exact (scale ignored), strings exact, row order
ignored. Every relaxation is opt-in through `CompareRules` and listed in the result's
`rules`, so a reviewer can see what "clean" meant.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from parity.models import MAX_SAMPLE_ROWS, DiffResult
from parity.verify.config import TableRules

_MAX_AGGREGATE_NOTES = 20
PRESENT = "<not null>"  # what a presence-only column's non-NULL values compare as


@dataclass(frozen=True)
class TableData:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]


class CompareRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered: bool = False
    float_tolerance: float = 1e-9
    ignore_trailing_spaces: bool = False
    case_insensitive: bool = False
    datetime_precision: Literal["us", "ms", "s"] = "ms"

    def describe(self) -> list[str]:
        rules = [
            "row order compared" if self.ordered else "row order ignored",
            "integers and decimals: exact value (scale ignored, 1.0 = 1.00)",
            f"floats: rounded to {self.float_tolerance:g} before comparison",
        ]
        if not (self.ignore_trailing_spaces or self.case_insensitive):
            rules.append("strings: exact (case- and trailing-space-sensitive)")
        if self.ignore_trailing_spaces:
            rules.append("strings: trailing spaces ignored")
        if self.case_insensitive:
            rules.append("strings: case-insensitive")
        rules.append(f"datetimes: truncated to {self.datetime_precision}")
        rules.append("NULL equals NULL")
        return rules


# --- normalisation --------------------------------------------------------------------------


def _truncate_micros(micro: int, precision: str) -> int:
    return {"us": micro, "ms": micro // 1000 * 1000, "s": 0}[precision]


def normalize(value: Any, rules: CompareRules) -> Any:
    """The comparable form of one value under the rules."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int | Decimal):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return value
        exact = Decimal(repr(value))
        if rules.float_tolerance <= 0:
            return exact
        places = max(0, round(-math.log10(rules.float_tolerance)))
        return exact.quantize(Decimal(1).scaleb(-places))
    if isinstance(value, str):
        if rules.ignore_trailing_spaces:
            value = value.rstrip(" ")
        return value.casefold() if rules.case_insensitive else value
    if isinstance(value, datetime | time):
        micro = _truncate_micros(value.microsecond, rules.datetime_precision)
        return value.replace(microsecond=micro)
    return value


def _json(value: Any) -> Any:
    return value if value is None or isinstance(value, bool) else str(value)


def _as_dict(columns: Sequence[str], row: Sequence[Any]) -> dict[str, Any]:
    return {c: _json(v) for c, v in zip(columns, row, strict=True)}


# --- diff -----------------------------------------------------------------------------------


def _project(data: TableData, columns: Sequence[str]) -> list[tuple[Any, ...]]:
    index = {c.lower(): i for i, c in enumerate(data.columns)}
    picks = [index[c] for c in columns]
    return [tuple(row[i] for i in picks) for row in data.rows]


def _presence(rows: list[tuple[Any, ...]], idx: set[int]) -> list[tuple[Any, ...]]:
    return [
        tuple(PRESENT if i in idx and v is not None else v for i, v in enumerate(r)) for r in rows
    ]


def _sort_key(item: Any) -> str:
    return repr(item)


def _aggregates(
    columns: Sequence[str],
    legacy: list[tuple[Any, ...]],
    target: list[tuple[Any, ...]],
    rules: CompareRules,
) -> list[str]:
    notes: list[str] = []
    for i, col in enumerate(columns):
        stats = []
        for rows in (legacy, target):
            vals = [normalize(r[i], rules) for r in rows]
            present = [v for v in vals if v is not None]
            s: dict[str, Any] = {"non_null": len(present), "distinct": len(set(present))}
            try:
                s["min"] = min(present) if present else None
                s["max"] = max(present) if present else None
            except TypeError:
                pass
            if present and all(isinstance(v, Decimal) for v in present):
                s["sum"] = sum(present, Decimal(0))
            stats.append(s)
        for name in ("non_null", "distinct", "min", "max", "sum"):
            a, b = stats[0].get(name), stats[1].get(name)
            if a != b:
                notes.append(f"{col}: {name} legacy={_json(a)} target={_json(b)}")
    return notes[:_MAX_AGGREGATE_NOTES]


def diff_table(
    legacy: TableData,
    target: TableData | None,
    *,
    seed_set: str,
    table: str,
    key: Sequence[str],
    rules: CompareRules,
    table_rules: TableRules | None = None,
) -> DiffResult:
    """Diff one output table. `key` is the legacy table's primary key ([] for none).
    `table_rules` are the declared per-table relaxations from parity.toml."""
    rule_notes = rules.describe() + (table_rules.describe() if table_rules else [])
    ignored = {c.lower() for c in table_rules.ignore} if table_rules else set()
    if table_rules and table_rules.key is not None:
        key = table_rules.key
    elif ignored & {k.lower() for k in key}:
        key = []  # the primary key is not compared, so it cannot match rows
    legacy_cols = [c.lower() for c in legacy.columns]
    if target is None:
        return DiffResult(
            seed_set=seed_set,
            table=table,
            legacy_rows=len(legacy.rows),
            target_rows=0,
            mismatched_rows=len(legacy.rows),
            sample=[
                {"kind": "missing_in_target", "row": _as_dict(legacy_cols, r)}
                for r in legacy.rows[:MAX_SAMPLE_ROWS]
            ],
            clean=False,
            key=[],
            rules=rule_notes,
            schema_mismatches=["target table missing"],
        )

    target_cols = [c.lower() for c in target.columns]
    common = [c for c in legacy_cols if c in target_cols and c not in ignored]
    schema = [f"missing column: {c}" for c in legacy_cols if c not in target_cols]
    schema += [f"unexpected column: {c}" for c in target_cols if c not in legacy_cols]
    left, right = _project(legacy, common), _project(target, common)
    if table_rules and table_rules.presence_only:
        presence = {c.lower() for c in table_rules.presence_only}
        idx = {i for i, c in enumerate(common) if c in presence}
        left, right = _presence(left, idx), _presence(right, idx)

    key_cols = [k.lower() for k in key]
    use_key = bool(key_cols) and all(k in common for k in key_cols)
    if use_key:
        idx = [common.index(k) for k in key_cols]
        lk = [tuple(normalize(r[i], rules) for i in idx) for r in left]
        rk = [tuple(normalize(r[i], rules) for i in idx) for r in right]
        if len(set(lk)) != len(lk) or len(set(rk)) != len(rk):
            use_key = False
            rule_notes.append(f"key ({', '.join(key_cols)}) not unique; compared as a multiset")
    elif key_cols:
        rule_notes.append(f"key ({', '.join(key_cols)}) not in both tables; compared as a multiset")

    if rules.ordered:
        mismatched, sample = _ordered(common, left, right, rules)
        used_key: list[str] = []
    elif use_key:
        rule_notes.append(f"rows matched on key ({', '.join(key_cols)})")
        mismatched, sample = _keyed(common, key_cols, left, right, rules)
        used_key = key_cols
    else:
        if not key_cols:
            rule_notes.append("no key: rows compared as a multiset")
        mismatched, sample = _multiset(common, left, right, rules)
        used_key = []

    clean = mismatched == 0 and len(left) == len(right) and not schema
    return DiffResult(
        seed_set=seed_set,
        table=table,
        legacy_rows=len(left),
        target_rows=len(right),
        mismatched_rows=mismatched,
        sample=[] if clean else sample[:MAX_SAMPLE_ROWS],
        clean=clean,
        key=used_key,
        rules=rule_notes,
        schema_mismatches=schema,
        aggregate_mismatches=_aggregates(common, left, right, rules),
    )


def _keyed(
    columns: Sequence[str],
    key_cols: Sequence[str],
    left: list[tuple[Any, ...]],
    right: list[tuple[Any, ...]],
    rules: CompareRules,
) -> tuple[int, list[dict[str, Any]]]:
    idx = [columns.index(k) for k in key_cols]

    def index(rows: list[tuple[Any, ...]]) -> dict[tuple[Any, ...], tuple[Any, ...]]:
        return {tuple(normalize(r[i], rules) for i in idx): r for r in rows}

    lmap, rmap = index(left), index(right)
    sample: list[dict[str, Any]] = []
    mismatched = 0
    for k in sorted(set(lmap) | set(rmap), key=_sort_key):
        lrow, rrow = lmap.get(k), rmap.get(k)
        key_dict = {c: _json(v) for c, v in zip(key_cols, k, strict=True)}
        if rrow is None:
            entry = {
                "kind": "missing_in_target",
                "key": key_dict,
                "legacy": _as_dict(columns, lrow),
            }
        elif lrow is None:
            entry = {
                "kind": "unexpected_in_target",
                "key": key_dict,
                "target": _as_dict(columns, rrow),
            }
        else:
            diff_cols = [
                c
                for i, c in enumerate(columns)
                if normalize(lrow[i], rules) != normalize(rrow[i], rules)
            ]
            if not diff_cols:
                continue
            entry = {
                "kind": "changed",
                "key": key_dict,
                "columns": diff_cols,
                "legacy": _as_dict(columns, lrow),
                "target": _as_dict(columns, rrow),
            }
        mismatched += 1
        if len(sample) < MAX_SAMPLE_ROWS:
            sample.append(entry)
    return mismatched, sample


def _multiset(
    columns: Sequence[str],
    left: list[tuple[Any, ...]],
    right: list[tuple[Any, ...]],
    rules: CompareRules,
) -> tuple[int, list[dict[str, Any]]]:
    def norm(rows: list[tuple[Any, ...]]) -> Counter[tuple[Any, ...]]:
        return Counter(tuple(normalize(v, rules) for v in r) for r in rows)

    lc, rc = norm(left), norm(right)
    only_left, only_right = lc - rc, rc - lc
    sample: list[dict[str, Any]] = []
    for kind, counter in (("missing_in_target", only_left), ("unexpected_in_target", only_right)):
        for row in sorted(counter, key=_sort_key):
            if len(sample) < MAX_SAMPLE_ROWS:
                sample.append({"kind": kind, "row": _as_dict(columns, row), "count": counter[row]})
    return sum(only_left.values()) + sum(only_right.values()), sample


def _ordered(
    columns: Sequence[str],
    left: list[tuple[Any, ...]],
    right: list[tuple[Any, ...]],
    rules: CompareRules,
) -> tuple[int, list[dict[str, Any]]]:
    sample: list[dict[str, Any]] = []
    mismatched = abs(len(left) - len(right))
    for pos, (a, b) in enumerate(zip(left, right, strict=False)):
        if tuple(normalize(v, rules) for v in a) != tuple(normalize(v, rules) for v in b):
            mismatched += 1
            if len(sample) < MAX_SAMPLE_ROWS:
                sample.append(
                    {
                        "kind": "changed",
                        "position": pos,
                        "legacy": _as_dict(columns, a),
                        "target": _as_dict(columns, b),
                    }  # fmt: skip
                )
    return mismatched, sample
