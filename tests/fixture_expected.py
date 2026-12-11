"""Hand-computed expected outputs of every fixture procedure on `sample_seed.sql`.

Shared by the SQL Server test (the legacy procedures must produce these rows) and the dbt
test (the reference models must produce the same rows in DuckDB). Each comment names the
trap a row demonstrates. Rows are compared as sets; decimals as `Decimal`.
"""

from decimal import Decimal as D
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
LEGACY_DIR = REPO_ROOT / "fixtures" / "legacy"
REFERENCE_DIR = REPO_ROOT / "evals" / "reference"

Row = tuple[Any, ...]

# procedure -> (output table, columns, expected rows)
EXPECTED: dict[str, tuple[str, tuple[str, ...], set[Row]]] = {
    "usp_load_active_customers": (
        "active_customers",
        ("customer_id", "full_name", "email", "region", "signup_year"),
        {
            (1, "Ada Lovelace", "ada.lovelace@example.com", "NORTH", 2021),  # trim + lower
            (2, "Grace Hopper", "grace@example.com", "NORTH", 2020),  # 'north ' -> NORTH
            (3, "Alan Turing", "alan@example.com", "NORTH", 2022),
            (4, None, "edsger@example.com", "SOUTH", 2019),  # NULL last name -> NULL full name
            (5, "Barbara Liskov", None, "SOUTH", 2023),
            (6, "Ken Thompson", "ken@example.com", None, 2021),
            (8, "Frances Allen", "frances@example.com", "WEST", 2024),  # 7 is inactive
        },
    ),
    "usp_sales_by_region": (
        "sales_by_region",
        ("region", "order_count", "customer_count", "units_sold", "gross_revenue"),
        {
            # 'Cancelled' and 'CANCELLED ' are excluded (case-insensitive, trailing spaces
            # ignored); order 1005 (NULL customer) and 1011 (orphan) drop out of the join.
            ("NORTH", 3, 3, 37, D("373.37")),
            ("SOUTH", 1, 1, 6, D("24.29")),  # 24.29375 rounded on insert
            (None, 1, 1, 3, D("55.99")),
            ("EAST", 1, 1, 5, D("50.00")),  # inactive customers still count
        },
    ),
    "usp_order_size_bands": (
        "order_size_bands",
        (
            "order_id",
            "channel",
            "line_count",
            "total_units",
            "avg_units_per_line",
            "shipping_fee",
            "size_band",
        ),
        {
            (1001, "web", 2, 5, 2, D("5.00"), "MEDIUM"),  # 5 / 2 = 2 (integer division)
            (1002, "web", 1, 1, 1, D("5.00"), "SMALL"),
            (1003, "store", 2, 7, 3, D("0.00"), "MEDIUM"),  # 7 / 2 = 3; NULL fee -> 0
            (1004, "unknow", 1, 25, 25, D("7.50"), "LARGE"),  # ISNULL truncates to VARCHAR(6)
            (1005, "phone", 1, 2, 2, D("0.00"), "SMALL"),
            (1006, "web", 1, 10, 10, D("5.00"), "MEDIUM"),
            (1007, "store", 3, 6, 2, D("2.50"), "MEDIUM"),
            (1008, "web", 2, 3, 1, D("0.00"), "SMALL"),
            (1009, "web", 1, 5, 5, D("5.00"), "MEDIUM"),
            (1010, "phone", 0, 0, 0, D("0.00"), "SMALL"),  # no lines: kept, no divide by zero
            (1011, "web", 1, 1, 1, D("5.00"), "SMALL"),
        },
    ),
    "usp_customer_net_value": (
        "customer_net_value",
        ("customer_id", "order_count", "gross_amount", "refund_amount", "net_amount", "value_tier"),
        {
            (1, 1, D("34.02"), D("0.00"), D("34.02"), "BRONZE"),
            (2, 1, D("112.05"), D("25.50"), D("86.55"), "SILVER"),  # NULL refund -> qty * price
            (3, 1, D("250.00"), D("45.00"), D("205.00"), "GOLD"),
            (5, 1, D("25.55"), D("10.05"), D("15.50"), "BRONZE"),
            (6, 1, D("55.99"), D("0.00"), D("55.99"), "SILVER"),
            (7, 1, D("50.00"), D("0.00"), D("50.00"), "SILVER"),
            # customer 4's only order is 'CANCELLED '; refund on it is ignored
        },
    ),
    "usp_top_products_by_category": (
        "top_products_by_category",
        (
            "category",
            "product_id",
            "product_name",
            "units_sold",
            "revenue",
            "sales_rank",
            "sales_dense_rank",
            "row_num",
        ),
        {
            # Hardware / 'hardware ' / HARDWARE share one partition (collation).
            ("Hardware", 101, "Widget", 33, D("330.00"), 1, 1, 1),
            ("hardware ", 102, "Gadget", 6, D("153.00"), 2, 2, 2),  # tie
            ("HARDWARE", 103, "Gizmo", 6, D("20.10"), 2, 2, 3),  # tie
            # 104 has RANK 4 (DENSE_RANK 3) and is filtered out
            ("Electronics", 105, "Cable", 2, D("4.02"), 1, 1, 1),
            ("electronics", 106, "Charger", 1, D("15.00"), 2, 2, 2),
            (None, 107, "Manual", 1, D("1.00"), 1, 1, 1),
        },
    ),
    "usp_upsert_dim_product": (
        "dim_product",
        (
            "product_id",
            "sku",
            "product_name",
            "category",
            "list_price",
            "is_current",
            "last_action",
        ),
        {
            # 'WIDGET' vs 'Widget' compares equal: no update
            (101, "SKU-101", "WIDGET", "Hardware", D("10.00"), True, "INSERT"),
            (102, "SKU-102", "Gadget", "hardware ", D("25.50"), True, "UPDATE"),  # price change
            # NULL <> 'HARDWARE' is unknown, so the change is missed
            (103, "SKU-103", "Gizmo", None, D("3.35"), True, "INSERT"),
            (104, "SKU-104", "Doohickey", "Hardware", D("7.25"), True, "INSERT"),
            (105, "SKU-105", "Cable", "Electronics", D("2.01"), True, "INSERT"),
            (106, "SKU-106", "Charger", "Electronics", D("15.00"), False, "RETIRE"),  # discontinued
            (107, "SKU-107", "Manual", "Uncategorized", D("1.00"), True, "INSERT"),
            (108, "SKU-108", "Sprocket", "Garden", D("4.99"), True, "INSERT"),
            (109, "SKU-109", "Old Thing", "Garden", D("9.99"), False, "RETIRE"),
        },
    ),
    "usp_compute_loyalty_points": (
        "loyalty_points",
        ("customer_id", "order_count", "total_spend", "avg_order_amount", "points", "tier"),
        {
            (1, 1, D("34.02"), D("34.02"), 3, "SILVER"),
            (2, 2, D("112.05"), D("56.03"), 11, "SILVER"),  # 56.025 rounds half away from zero
            (3, 1, D("250.00"), D("250.00"), 25, "GOLD"),
            (4, 0, D("0.00"), D("0.00"), 0, "NONE"),
            (5, 1, D("25.55"), D("25.55"), 2, "SILVER"),
            (6, 1, D("55.99"), D("55.99"), 5, "SILVER"),
            (8, 0, D("0.00"), D("0.00"), 0, "NONE"),
        },
    ),
    "usp_dynamic_region_report": (
        "region_report",
        ("region", "customer_id", "gross_revenue"),
        {
            ("NORTH", 3, D("250.00")),
            ("NORTH", 2, D("112.05")),
            (None, 6, D("55.99")),
            ("EAST", 7, D("50.00")),
            ("NORTH", 1, D("34.02")),
        },
    ),
}

PROCEDURE_FILES: dict[str, str] = {
    "usp_load_active_customers": "01_load_active_customers.sql",
    "usp_sales_by_region": "02_sales_by_region.sql",
    "usp_order_size_bands": "03_order_size_bands.sql",
    "usp_customer_net_value": "04_customer_net_value.sql",
    "usp_top_products_by_category": "05_top_products_by_category.sql",
    "usp_upsert_dim_product": "06_upsert_dim_product.sql",
    "usp_compute_loyalty_points": "07_compute_loyalty_points.sql",
    "usp_dynamic_region_report": "08_dynamic_region_report.sql",
}

# Procedures with a hand-written reference dbt model (08 is expected NEEDS_HUMAN).
REFERENCE_MODELS: dict[str, str] = {
    proc: table for proc, (table, _, _) in EXPECTED.items() if proc != "usp_dynamic_region_report"
}
