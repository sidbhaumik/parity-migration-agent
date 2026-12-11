"""Target runner: seeds into DuckDB, dbt run + test, outputs read back (no SQL Server)."""

import shutil
from pathlib import Path

import pytest

from parity.verify import (
    CompareRules,
    TableData,
    TargetRunner,
    diff_table,
    generate_seed_sets,
    harvest_literals,
    load_sql_seed,
    parse_schema,
)
from tests.fixture_expected import EXPECTED, LEGACY_DIR, REFERENCE_DIR, REFERENCE_MODELS

SCHEMA = parse_schema((LEGACY_DIR / "schema.sql").read_text())
INPUTS = [SCHEMA[t] for t in ("dbo.customers", "dbo.products", "dbo.orders", "dbo.order_lines",
                              "dbo.returns", "rpt.dim_product")]  # fmt: skip
SAMPLE = load_sql_seed((LEGACY_DIR / "sample_seed.sql").read_text(), INPUTS)
MODELS = sorted(REFERENCE_MODELS.values())


def _copy_reference(tmp_path: Path) -> Path:
    dest = tmp_path / "project"
    shutil.copytree(
        REFERENCE_DIR, dest, ignore=shutil.ignore_patterns("target", "logs", "*.duckdb")
    )
    return dest


def test_reference_on_sample_matches_expected(tmp_path: Path) -> None:
    runner = TargetRunner(REFERENCE_DIR, SCHEMA, tmp_path)
    result = runner.run(SAMPLE, MODELS)
    assert result.built and result.tests_passed, result.messages
    for proc, table in REFERENCE_MODELS.items():
        _, columns, expected = EXPECTED[proc]
        legacy = TableData(columns=columns, rows=tuple(expected))
        d = diff_table(
            legacy,
            result.outputs[table],
            seed_set="sample",
            table=table,
            key=[],
            rules=CompareRules(),
        )
        assert d.clean, (table, d.sample, d.schema_mismatches)


def test_consecutive_seeds_use_their_own_database(tmp_path: Path) -> None:
    """dbt-duckdb keeps a connection open in-process; a second run must not reuse it."""
    runner = TargetRunner(REFERENCE_DIR, SCHEMA, tmp_path)
    literals = harvest_literals(p.read_text() for p in (LEGACY_DIR / "procedures").glob("*.sql"))
    sets = {s.name: s for s in generate_seed_sets(INPUTS, literals, seed=0)}
    first = runner.run(SAMPLE, ["active_customers"]).outputs["active_customers"]
    empty = runner.run(sets["empty"], ["active_customers"]).outputs["active_customers"]
    again = runner.run(SAMPLE, ["active_customers"]).outputs["active_customers"]
    assert len(first.rows) == 7 and len(empty.rows) == 0 and again == first


def test_only_selected_models_are_read(tmp_path: Path) -> None:
    result = TargetRunner(REFERENCE_DIR, SCHEMA, tmp_path).run(SAMPLE, ["order_size_bands"])
    assert set(result.outputs) == {"order_size_bands"}
    assert result.outputs["order_size_bands"].columns[0] == "order_id"


def test_broken_model_is_not_built(tmp_path: Path) -> None:
    project = _copy_reference(tmp_path)
    (project / "models" / "marts" / "active_customers.sql").write_text("select from nowhere (")
    result = TargetRunner(project, SCHEMA, tmp_path / "work").run(SAMPLE, ["active_customers"])
    assert not result.built
    assert "active_customers" not in result.outputs
    assert result.messages


def test_failing_dbt_test_still_builds(tmp_path: Path) -> None:
    project = _copy_reference(tmp_path)
    model = project / "models" / "marts" / "loyalty_points.sql"
    model.write_text(model.read_text().replace("else 'NONE'", "else 'ZERO'"))
    result = TargetRunner(project, SCHEMA, tmp_path / "work").run(SAMPLE, ["loyalty_points"])
    assert result.built and not result.tests_passed
    assert "ZERO" in {r[-1] for r in result.outputs["loyalty_points"].rows}


def test_missing_model_is_not_built(tmp_path: Path) -> None:
    result = TargetRunner(REFERENCE_DIR, SCHEMA, tmp_path).run(SAMPLE, ["no_such_model"])
    assert not result.built


@pytest.mark.parametrize("bad", ["../escape", "a;b", "x y", ""])
def test_model_names_are_validated(tmp_path: Path, bad: str) -> None:
    with pytest.raises(ValueError):
        TargetRunner(REFERENCE_DIR, SCHEMA, tmp_path).run(SAMPLE, [bad])
