"""Mutation test: small breaking edits to the reference models must never verify.

A mutant is a plausible translation mistake. The harness must report it as not VERIFIED on at
least one seed set. Run with: uv run pytest -q -m mssql
"""

import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from parity.verify import LegacyOutputs, LegacyProject, SeedSet, verify_project
from tests.fixture_expected import REFERENCE_DIR, REFERENCE_MODELS

pytestmark = pytest.mark.mssql


@dataclass(frozen=True)
class Mutant:
    id: str
    procedure: str
    file: str  # relative to the reference project
    old: str
    new: str


MUTANTS = [
    Mutant("01-drop-where", "usp_load_active_customers", "models/marts/active_customers.sql",
           "where is_active", ""),
    Mutant("01-no-ltrim", "usp_load_active_customers", "models/marts/active_customers.sql",
           "lower(ltrim(rtrim(email)))", "lower(rtrim(email))"),
    Mutant("01-concat-ws", "usp_load_active_customers", "models/marts/active_customers.sql",
           "first_name || ' ' || last_name", "concat_ws(' ', first_name, last_name)"),
    Mutant("02-left-join-customers", "usp_sales_by_region", "models/marts/sales_by_region.sql",
           "inner join {{ ref('stg_customers') }}", "left join {{ ref('stg_customers') }}"),
    Mutant("02-float-division", "usp_sales_by_region", "models/marts/sales_by_region.sql",
           "as decimal(18, 4)\n            ) * 0.01", "as decimal(18, 4)\n            ) / 100"),
    Mutant("stg-cancelled-case-sensitive", "usp_sales_by_region", "models/staging/stg_orders.sql",
           "lower(rtrim(status)) = 'cancelled'", "status = 'cancelled'"),
    Mutant("03-isnull-typing", "usp_order_size_bands", "models/marts/order_size_bands.sql",
           "coalesce(channel, substr('unknown', 1, 6))", "coalesce(channel, 'unknown')"),
    Mutant("03-true-division", "usp_order_size_bands", "models/marts/order_size_bands.sql",
           "total_units // line_count", "total_units / line_count"),
    Mutant("04-inner-join-refunds", "usp_customer_net_value", "models/marts/customer_net_value.sql",
           "left join {{ ref('int_order_refunds') }}", "inner join {{ ref('int_order_refunds') }}"),
    Mutant("04-swap-coalesce", "usp_customer_net_value",
           "models/intermediate/int_order_refunds.sql",
           "coalesce(r.refund_amount, r.quantity * ol.unit_price)",
           "coalesce(r.quantity * ol.unit_price, r.refund_amount)"),
    Mutant("05-dense-rank-filter", "usp_top_products_by_category",
           "models/marts/top_products_by_category.sql",
           "where sales_rank <= 3", "where sales_dense_rank <= 3"),
    Mutant("05-raw-partition", "usp_top_products_by_category",
           "models/marts/top_products_by_category.sql",
           "partition by lower(rtrim(category)) order by units_sold desc\n        ) as sales_rank,",
           "partition by category order by units_sold desc\n        ) as sales_rank,"),
    Mutant("06-ignore-is-current", "usp_upsert_dim_product", "models/marts/dim_product.sql",
           "or t.list_price <> s.list_price\n            or not t.is_current,",
           "or t.list_price <> s.list_price,"),
    Mutant("06-null-is-change", "usp_upsert_dim_product", "models/marts/dim_product.sql",
           "            false\n        ) as changed", "            true\n        ) as changed"),
    Mutant("07-float-average", "usp_compute_loyalty_points", "models/marts/loyalty_points.sql",
           "else cast(\n                sign(spend_cents) * ((abs(spend_cents) * 2 + order_count)"
           " // (2 * order_count))\n                as decimal(14, 0)\n            ) * 0.01",
           "else round(total_spend / order_count, 2)"),
    Mutant("07-tier-boundary", "usp_compute_loyalty_points", "models/marts/loyalty_points.sql",
           "when points > 0 then 'SILVER'", "when points >= 0 then 'SILVER'"),
]  # fmt: skip


def test_mutants_cover_every_reference_model() -> None:
    assert {m.procedure for m in MUTANTS} == set(REFERENCE_MODELS)
    assert len({m.id for m in MUTANTS}) == len(MUTANTS)


def _apply(mutant: Mutant, dest: Path) -> Path:
    project = dest / "project"
    shutil.copytree(
        REFERENCE_DIR, project, ignore=shutil.ignore_patterns("target", "logs", "*.duckdb")
    )
    path = project / mutant.file
    text = path.read_text()
    assert text.count(mutant.old) == 1, f"{mutant.id}: edit does not apply exactly once"
    path.write_text(text.replace(mutant.old, mutant.new))
    return project


@pytest.mark.parametrize("mutant", MUTANTS, ids=lambda m: m.id)
def test_mutant_is_caught(
    mutant: Mutant,
    legacy_project: LegacyProject,
    legacy_outputs: LegacyOutputs,
    seed_sets: list[SeedSet],
    tmp_path: Path,
) -> None:
    project = _apply(mutant, tmp_path)
    analysis = next(a for a in legacy_project.analyses if a.name == f"dbo.{mutant.procedure}")
    # The hand-written sample plants every trap on purpose, so it is left out: the generated
    # sets alone must catch each mutant, as they do on fresh seed numbers in Phase 6.
    generated = [s for s in seed_sets if s.name != "sample"]
    (result,) = verify_project(
        legacy_project,
        [analysis],
        legacy_outputs,
        project,
        generated,
        work_dir=tmp_path / "work",
        stop_on_failure=True,
    )
    assert result.built, f"{mutant.id} does not build: a broken mutant proves nothing"
    assert result.status == "MISMATCH", f"{mutant.id} survived every generated seed set"
