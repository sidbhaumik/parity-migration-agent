"""Schema parsing and seed generation (pure, no SQL Server)."""

from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from parity.verify import (
    SEED_SET_NAMES,
    SeedSet,
    Table,
    duckdb_ddl,
    generate_seed_sets,
    harvest_literals,
    infer_references,
    load_sql_seed,
    parse_schema,
)
from parity.verify.seeds import BOUNDARY_DATES

LEGACY = Path(__file__).resolve().parent.parent / "fixtures" / "legacy"
SCHEMA = parse_schema((LEGACY / "schema.sql").read_text())
INPUTS = ["dbo.customers", "dbo.products", "dbo.orders", "dbo.order_lines", "dbo.returns",
          "rpt.dim_product"]  # fmt: skip
INPUT_TABLES = [SCHEMA[t] for t in INPUTS]
LITERALS = harvest_literals(p.read_text() for p in sorted((LEGACY / "procedures").glob("*.sql")))


@pytest.fixture(scope="module")
def seed_sets() -> dict[str, SeedSet]:
    return {s.name: s for s in generate_seed_sets(INPUT_TABLES, LITERALS, seed=0)}


# --- schema ---------------------------------------------------------------------------------


def test_parse_schema_tables() -> None:
    assert len(SCHEMA) == 13
    assert {"dbo.customers", "rpt.dim_product", "rpt.region_report"} <= set(SCHEMA)


def test_parse_schema_columns() -> None:
    customers = SCHEMA["dbo.customers"]
    assert customers.primary_key == ("customer_id",)
    cid = customers.column("customer_id")
    assert (cid.type, cid.nullable) == ("INT", False)
    region = customers.column("region")
    assert (region.type, region.length, region.nullable, region.is_unicode) == (
        "NVARCHAR",
        20,
        True,
        True,
    )
    channel = SCHEMA["dbo.orders"].column("channel")
    assert (channel.type, channel.length, channel.is_unicode) == ("VARCHAR", 6, False)
    price = SCHEMA["dbo.products"].column("unit_price")
    assert (price.type, price.precision, price.scale) == ("DECIMAL", 10, 2)
    assert SCHEMA["rpt.sales_by_region"].primary_key == ()


def test_infer_references() -> None:
    refs = infer_references(INPUT_TABLES)
    assert refs == {
        ("dbo.orders", "customer_id"): "dbo.customers",
        ("dbo.order_lines", "order_id"): "dbo.orders",
        ("dbo.order_lines", "product_id"): "dbo.products",
        ("dbo.returns", "order_line_id"): "dbo.order_lines",
        ("rpt.dim_product", "product_id"): "dbo.products",
    }


def test_duckdb_ddl_runs_and_maps_bit_to_boolean() -> None:
    con = duckdb.connect()
    con.execute(duckdb_ddl(SCHEMA.values()))
    types = dict(
        con.execute(
            "select column_name, data_type from information_schema.columns "
            "where table_schema = 'dbo' and table_name = 'customers'"
        ).fetchall()
    )
    assert types["is_active"] == "BOOLEAN"
    assert types["signup_date"] == "DATE"


# --- literals -------------------------------------------------------------------------------


def test_harvest_literals() -> None:
    assert {"cancelled", "Uncategorized", "unknown", "GOLD"} <= set(LITERALS)
    assert all(len(v) <= 30 and "SELECT" not in v.upper() for v in LITERALS)
    assert list(LITERALS) == sorted(LITERALS)
    # Literals compared in predicates (status <> 'cancelled') weigh more than output constants.
    assert LITERALS["cancelled"] > LITERALS["GOLD"] >= 1


# --- generation -----------------------------------------------------------------------------


def test_all_seed_sets_generated(seed_sets: dict[str, SeedSet]) -> None:
    assert tuple(seed_sets) == SEED_SET_NAMES
    for s in seed_sets.values():
        assert set(s.tables) == set(INPUTS)
        assert s.seed == 0


def test_deterministic_per_seed_number() -> None:
    a = generate_seed_sets(INPUT_TABLES, LITERALS, seed=7)
    b = generate_seed_sets(INPUT_TABLES, LITERALS, seed=7)
    c = generate_seed_sets(INPUT_TABLES, LITERALS, seed=8)
    assert a == b
    assert a[0].tables != c[0].tables


def _values(s: SeedSet, table: str, column: str) -> list:
    t = s.tables[table]
    i = t.columns.index(column)
    return [r[i] for r in t.rows]


@pytest.mark.parametrize("name", SEED_SET_NAMES)
def test_rows_respect_the_ddl(seed_sets: dict[str, SeedSet], name: str) -> None:
    s = seed_sets[name]
    for qualified, data in s.tables.items():
        table: Table = SCHEMA[qualified]
        assert data.columns == tuple(c.name for c in table.columns)
        if table.primary_key:
            keys = [tuple(r[data.columns.index(k)] for k in table.primary_key) for r in data.rows]
            assert len(keys) == len(set(keys)), f"{name}: duplicate key in {qualified}"
        for col in table.columns:
            for v in _values(s, qualified, col.name):
                if v is None:
                    assert col.nullable, f"{name}: NULL in {qualified}.{col.name}"
                elif col.is_string:
                    assert isinstance(v, str) and len(v) <= col.length
                    if not col.is_unicode:
                        assert v.isascii(), f"{name}: non-ASCII in VARCHAR {col.name}"
                elif col.is_bool:
                    assert isinstance(v, bool)
                elif col.is_int:
                    assert isinstance(v, int) and not isinstance(v, bool)
                elif col.is_decimal:
                    assert isinstance(v, Decimal)
                    assert v == v.quantize(Decimal(1).scaleb(-col.scale))
                    assert abs(v) < Decimal(10) ** (col.precision - col.scale)
                elif col.is_date:
                    assert isinstance(v, date)


def test_typical_exercises_joins(seed_sets: dict[str, SeedSet]) -> None:
    s = seed_sets["typical"]
    customer_ids = set(_values(s, "dbo.customers", "customer_id"))
    order_customers = _values(s, "dbo.orders", "customer_id")
    assert any(v in customer_ids for v in order_customers)
    assert any(v is not None and v not in customer_ids for v in order_customers)  # orphans
    assert None in order_customers
    statuses = {v.lower() for v in _values(s, "dbo.orders", "status")}
    assert "cancelled" in statuses  # harvested from the procedures
    assert len(s.tables["dbo.order_lines"].rows) > len(s.tables["dbo.orders"].rows)


@pytest.mark.parametrize("seed", range(10))
def test_compared_literal_reaches_joinable_rows(seed: int) -> None:
    """`status <> 'cancelled'` must have cancelled orders that join a known customer."""
    s = generate_seed_sets(INPUT_TABLES, LITERALS, seed=seed, names=["typical"])[0]
    customers = set(_values(s, "dbo.customers", "customer_id"))
    orders = s.tables["dbo.orders"]
    status_i, cust_i = orders.columns.index("status"), orders.columns.index("customer_id")
    joined = [r for r in orders.rows if r[status_i] == "cancelled" and r[cust_i] in customers]
    assert len(joined) >= 3


def test_typical_has_repeated_group_values(seed_sets: dict[str, SeedSet]) -> None:
    regions = Counter(_values(seed_sets["typical"], "dbo.customers", "region"))
    assert max(regions.values()) >= 2


def test_mirror_columns_sometimes_match_parent(seed_sets: dict[str, SeedSet]) -> None:
    s = seed_sets["typical"]
    products = {r[0]: r for r in s.tables["dbo.products"].rows}
    name_i = s.tables["dbo.products"].columns.index("product_name")
    dim = s.tables["rpt.dim_product"]
    dim_name_i = dim.columns.index("product_name")
    matches = [r for r in dim.rows if r[0] in products and r[dim_name_i] == products[r[0]][name_i]]
    assert matches  # some dimension rows are unchanged, so MERGE has nothing to update
    assert any(r[0] not in products for r in dim.rows)  # and some are retired


def test_empty(seed_sets: dict[str, SeedSet]) -> None:
    assert all(not t.rows for t in seed_sets["empty"].tables.values())


def _null_share(s: SeedSet) -> float:
    vals = _values(s, "dbo.customers", "email") + _values(s, "dbo.orders", "channel")
    return sum(v is None for v in vals) / len(vals)


def test_nulls(seed_sets: dict[str, SeedSet]) -> None:
    assert _null_share(seed_sets["nulls"]) > _null_share(seed_sets["typical"])
    assert _null_share(seed_sets["nulls"]) >= 0.3


def test_duplicates(seed_sets: dict[str, SeedSet]) -> None:
    s = seed_sets["duplicates"]
    t = s.tables["dbo.order_lines"]
    non_key = Counter(r[1:] for r in t.rows)
    assert max(non_key.values()) >= 2
    # Cloned entities: products whose line sets are identical apart from keys.
    products = s.tables["dbo.products"]
    assert len(products.rows) > len(seed_sets["typical"].tables["dbo.products"].rows)
    clone = products.rows[-1]
    original = next(r for r in products.rows if r[1:] == clone[1:] and r[0] != clone[0])
    lines_of = lambda pid: sorted(r[1:2] + r[3:] for r in t.rows if r[2] == pid)  # noqa: E731
    assert lines_of(clone[0]) == lines_of(original[0]) and lines_of(clone[0])


def test_boundary_dates(seed_sets: dict[str, SeedSet]) -> None:
    dates = set(_values(seed_sets["boundary_dates"], "dbo.customers", "signup_date"))
    assert dates <= set(BOUNDARY_DATES)
    assert date(1, 1, 1) in BOUNDARY_DATES and date(9999, 12, 31) in BOUNDARY_DATES
    assert len(dates) >= 3


def test_extreme_numbers(seed_sets: dict[str, SeedSet]) -> None:
    s = seed_sets["extreme_numbers"]
    prices = _values(s, "dbo.order_lines", "unit_price")
    quantities = _values(s, "dbo.order_lines", "quantity")
    assert any(p < 0 for p in prices) and any(p == 0 for p in prices)
    assert any(q < 0 for q in quantities)
    assert max(prices) >= Decimal("10000")


def test_half_cents(seed_sets: dict[str, SeedSet]) -> None:
    s = seed_sets["half_cents"]
    prices = [p for p in _values(s, "dbo.order_lines", "unit_price") if p is not None]
    assert sum(p * 100 % 2 == 1 for p in prices) >= len(prices) * 3 // 4  # odd cents
    assert Decimal(50) in set(_values(s, "dbo.order_lines", "discount_pct"))


def test_snapshot_rows_copy_their_parent(seed_sets: dict[str, SeedSet]) -> None:
    s = seed_sets["typical"]
    products = {r[0]: r for r in s.tables["dbo.products"].rows}
    copies = [
        r for r in s.tables["rpt.dim_product"].rows
        if r[0] in products and r[1:5] == products[r[0]][1:5]  # sku, name, category, price
    ]  # fmt: skip
    assert len(copies) >= 2


def test_unicode(seed_sets: dict[str, SeedSet]) -> None:
    s = seed_sets["unicode"]
    names = [v for v in _values(s, "dbo.customers", "first_name") if v]
    assert any(not v.isascii() for v in names)


def test_trailing_spaces(seed_sets: dict[str, SeedSet]) -> None:
    s = seed_sets["trailing_spaces"]
    vals = [v for v in _values(s, "dbo.orders", "status") if v]
    assert any(v != v.rstrip() for v in vals)
    assert any(v != v.lower() for v in vals)
    emails = [v for v in _values(s, "dbo.customers", "email") if v]
    assert any(v != v.lstrip() for v in emails)


@pytest.mark.parametrize("name", SEED_SET_NAMES)
def test_seed_sets_load_into_duckdb(seed_sets: dict[str, SeedSet], name: str) -> None:
    con = duckdb.connect()
    con.execute(duckdb_ddl(SCHEMA.values()))
    for qualified, data in seed_sets[name].tables.items():
        if data.rows:
            marks = ", ".join("?" for _ in data.columns)
            con.executemany(f"insert into {qualified} values ({marks})", list(data.rows))
        count = con.execute(f"select count(*) from {qualified}").fetchone()[0]
        assert count == len(data.rows)


# --- sample seed ----------------------------------------------------------------------------


def test_load_sql_seed_sample() -> None:
    s = load_sql_seed((LEGACY / "sample_seed.sql").read_text(), INPUT_TABLES)
    assert s.name == "sample"
    assert set(s.tables) == set(INPUTS)
    assert len(s.tables["dbo.customers"].rows) == 8
    ada = s.tables["dbo.customers"].rows[0]
    assert ada == (
        1,
        "Ada",
        "Lovelace",
        " Ada.Lovelace@Example.com ",
        "North",
        date(2021, 3, 14),
        True,
    )
    order_1005 = next(r for r in s.tables["dbo.orders"].rows if r[0] == 1005)
    assert order_1005[1] is None
    prices = _values(s, "dbo.products", "unit_price")
    assert Decimal("3.35") in prices and all(isinstance(p, Decimal) for p in prices)
    assert s.tables["rpt.dim_product"].rows  # pre-existing MERGE target state
