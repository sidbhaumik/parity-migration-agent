"""Data diff: comparison rules, keyed and multiset diffs, schema checks (pure)."""

import json
from datetime import datetime
from decimal import Decimal as D

from parity.verify import CompareRules, TableData, diff_table

COLS = ("id", "name", "amount")


def _t(*rows, columns=COLS) -> TableData:
    return TableData(columns=tuple(columns), rows=tuple(rows))


def _diff(legacy, target, key=("id",), rules=None):
    return diff_table(
        legacy,
        target,
        seed_set="typical",
        table="rpt.x",
        key=list(key),
        rules=rules or CompareRules(),
    )


def test_identical_is_clean() -> None:
    a = _t((1, "a", D("1.00")), (2, "b", None))
    d = _diff(a, a)
    assert d.clean and d.mismatched_rows == 0 and d.legacy_rows == d.target_rows == 2
    assert d.key == ["id"]


def test_row_order_ignored() -> None:
    d = _diff(_t((1, "a", D("1")), (2, "b", D("2"))), _t((2, "b", D("2")), (1, "a", D("1"))))
    assert d.clean


def test_missing_and_extra_rows() -> None:
    d = _diff(_t((1, "a", D("1")), (2, "b", D("2"))), _t((1, "a", D("1")), (3, "c", D("3"))))
    assert not d.clean and d.mismatched_rows == 2
    kinds = sorted(s["kind"] for s in d.sample)
    assert kinds == ["missing_in_target", "unexpected_in_target"]


def test_changed_value_reports_columns() -> None:
    d = _diff(_t((1, "a", D("56.03"))), _t((1, "a", D("56.02"))))
    assert d.mismatched_rows == 1
    (s,) = d.sample
    assert s["kind"] == "changed" and s["columns"] == ["amount"]
    assert s["key"] == {"id": "1"}
    assert s["legacy"]["amount"] == "56.03" and s["target"]["amount"] == "56.02"


def test_decimal_scale_does_not_matter() -> None:
    assert _diff(_t((1, "a", D("56.03"))), _t((1, "a", D("56.030")))).clean
    assert _diff(_t((1, "a", 3)), _t((1, "a", D("3.00")))).clean


def test_float_tolerance() -> None:
    assert _diff(_t((1, "a", 0.1 + 0.2)), _t((1, "a", 0.3))).clean
    # A float that rounded differently is a real difference.
    assert not _diff(_t((1, "a", D("56.03"))), _t((1, "a", 56.025000000000006))).clean
    assert _diff(_t((1, "a", D("373.37"))), _t((1, "a", 373.37))).clean


def test_strings_exact_by_default() -> None:
    assert not _diff(_t((1, "NORTH", None)), _t((1, "north", None))).clean
    assert not _diff(_t((1, "a ", None)), _t((1, "a", None))).clean


def test_string_relaxations_are_opt_in_and_recorded() -> None:
    rules = CompareRules(ignore_trailing_spaces=True, case_insensitive=True)
    d = _diff(_t((1, "NORTH ", None)), _t((1, "north", None)), rules=rules)
    assert d.clean
    assert any("trailing" in r for r in d.rules) and any("case" in r for r in d.rules)
    default = _diff(_t((1, "a", None)), _t((1, "a", None)))
    assert any("exact" in r for r in default.rules)
    assert any("order" in r for r in default.rules)


def test_null_equals_null_but_not_value() -> None:
    assert _diff(_t((1, None, None)), _t((1, None, None))).clean
    assert not _diff(_t((1, None, None)), _t((1, "", None))).clean
    assert not _diff(_t((1, "a", None)), _t((1, "a", D("0")))).clean


def test_bool_and_bit() -> None:
    assert _diff(_t((1, "a", True)), _t((1, "a", True))).clean
    assert not _diff(_t((1, "a", True)), _t((1, "a", False))).clean


def test_multiset_counts_duplicates() -> None:
    legacy = _t(("N", 1), ("N", 1), columns=("region", "n"))
    target = _t(("N", 1), columns=("region", "n"))
    d = _diff(legacy, target, key=())
    assert not d.clean and d.mismatched_rows == 1 and d.key == []


def test_non_unique_key_falls_back_to_multiset() -> None:
    legacy = _t((1, "a", None), (1, "b", None))
    d = _diff(legacy, legacy)
    assert d.clean and d.key == []
    assert any("not unique" in r for r in d.rules)


def test_missing_column_is_a_schema_mismatch() -> None:
    legacy = _t((1, "a", D("1")))
    target = _t((1, "a"), columns=("id", "name"))
    d = _diff(legacy, target)
    assert not d.clean
    assert d.schema_mismatches == ["missing column: amount"]
    assert d.mismatched_rows == 0  # the common columns agree


def test_extra_column_and_case_insensitive_names() -> None:
    legacy = _t((1, "a", D("1")))
    target = _t((1, "a", D("1"), 9), columns=("ID", "Name", "AMOUNT", "debug"))
    d = _diff(legacy, target)
    assert d.schema_mismatches == ["unexpected column: debug"]


def test_target_missing() -> None:
    d = _diff(_t((1, "a", D("1"))), None)
    assert not d.clean and d.target_rows == 0 and d.mismatched_rows == 1
    assert d.schema_mismatches == ["target table missing"]


def test_empty_both_sides_clean() -> None:
    assert _diff(_t(), _t()).clean


def test_sample_is_capped_and_json_safe() -> None:
    legacy = _t(*[(i, f"n{i}", D(i)) for i in range(30)])
    target = _t(*[(i, f"n{i}", D(i + 1)) for i in range(30)])
    d = _diff(legacy, target)
    assert d.mismatched_rows == 30 and len(d.sample) == 10
    json.dumps(d.model_dump())


def test_datetime_precision() -> None:
    a = datetime(2024, 1, 1, 12, 0, 0, 123456)
    b = datetime(2024, 1, 1, 12, 0, 0, 123000)
    cols = ("id", "ts")
    assert _diff(_t((1, a), columns=cols), _t((1, b), columns=cols)).clean  # default: ms
    strict = CompareRules(datetime_precision="us")
    assert not _diff(_t((1, a), columns=cols), _t((1, b), columns=cols), rules=strict).clean


def test_aggregate_mismatches_listed() -> None:
    d = _diff(_t((1, "a", D("1")), (2, "b", D("2"))), _t((1, "a", D("1")), (2, "b", D("5"))))
    assert any(m.startswith("amount: sum") for m in d.aggregate_mismatches)
    assert not any(m.startswith("name") for m in d.aggregate_mismatches)
