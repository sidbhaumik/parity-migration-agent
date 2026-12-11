"""Tests for the core pydantic models."""

import pytest
from pydantic import ValidationError

from parity.models import Construct, DiffResult, Migration, compute_status


def _clean_diff(seed_set: str = "typical") -> DiffResult:
    return DiffResult(
        seed_set=seed_set,
        table="rpt.sales_by_region",
        legacy_rows=4,
        target_rows=4,
        mismatched_rows=0,
        clean=True,
    )


def _dirty_diff() -> DiffResult:
    return DiffResult(
        seed_set="nulls",
        table="rpt.sales_by_region",
        legacy_rows=4,
        target_rows=5,
        mismatched_rows=1,
        sample=[{"side": "target", "region": None, "total": 10}],
        clean=False,
    )


class TestConstruct:
    def test_location(self) -> None:
        c = Construct(kind="cursor", path="fixtures/legacy/procedures/07.sql", line=12)
        assert c.location == "fixtures/legacy/procedures/07.sql:12"

    @pytest.mark.parametrize("line", [0, -1])
    def test_line_must_be_positive(self, line: int) -> None:
        with pytest.raises(ValidationError):
            Construct(kind="cursor", path="p.sql", line=line)

    def test_empty_kind_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Construct(kind="", path="p.sql", line=1)

    def test_extra_fields_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Construct(kind="merge", path="p.sql", line=1, severity="high")  # type: ignore[call-arg]


class TestDiffResult:
    def test_clean_diff(self) -> None:
        assert _clean_diff().clean

    def test_clean_with_mismatches_rejected(self) -> None:
        with pytest.raises(ValidationError, match="clean must be true"):
            DiffResult(
                seed_set="typical",
                table="t",
                legacy_rows=3,
                target_rows=3,
                mismatched_rows=1,
                clean=True,
            )

    def test_clean_with_row_count_gap_rejected(self) -> None:
        with pytest.raises(ValidationError, match="clean must be true"):
            DiffResult(
                seed_set="typical",
                table="t",
                legacy_rows=3,
                target_rows=2,
                mismatched_rows=0,
                clean=True,
            )

    def test_not_clean_without_differences_rejected(self) -> None:
        with pytest.raises(ValidationError, match="clean must be true"):
            DiffResult(
                seed_set="typical",
                table="t",
                legacy_rows=3,
                target_rows=3,
                mismatched_rows=0,
                clean=False,
            )

    def test_clean_with_samples_rejected(self) -> None:
        with pytest.raises(ValidationError, match="samples"):
            DiffResult(
                seed_set="typical",
                table="t",
                legacy_rows=1,
                target_rows=1,
                mismatched_rows=0,
                sample=[{"a": 1}],
                clean=True,
            )

    def test_sample_capped_at_ten(self) -> None:
        with pytest.raises(ValidationError):
            DiffResult(
                seed_set="typical",
                table="t",
                legacy_rows=20,
                target_rows=20,
                mismatched_rows=11,
                sample=[{"i": i} for i in range(11)],
                clean=False,
            )

    def test_negative_counts_rejected(self) -> None:
        with pytest.raises(ValidationError):
            DiffResult(
                seed_set="typical",
                table="t",
                legacy_rows=-1,
                target_rows=0,
                mismatched_rows=1,
                clean=False,
            )


class TestMigration:
    def test_verified_with_clean_diffs(self) -> None:
        m = Migration(
            procedure="dbo.usp_sales_by_region",
            status="VERIFIED",
            models=["models/marts/sales_by_region.sql"],
            diffs=[_clean_diff("typical"), _clean_diff("nulls")],
            attempts=1,
        )
        assert m.status == "VERIFIED"

    def test_verified_without_diffs_rejected(self) -> None:
        with pytest.raises(ValidationError, match="VERIFIED requires"):
            Migration(procedure="p", status="VERIFIED")

    def test_verified_with_dirty_diff_rejected(self) -> None:
        with pytest.raises(ValidationError, match="VERIFIED requires"):
            Migration(procedure="p", status="VERIFIED", diffs=[_clean_diff(), _dirty_diff()])

    def test_unknown_status_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Migration(procedure="p", status="DONE")  # type: ignore[arg-type]

    def test_json_round_trip(self) -> None:
        m = Migration(
            procedure="dbo.usp_dynamic_region_report",
            status="NEEDS_HUMAN",
            constructs=[Construct(kind="dynamic_sql", path="08.sql", line=20)],
            diffs=[_dirty_diff()],
            attempts=0,
            notes="dynamic SQL built from a runtime string",
        )
        assert Migration.model_validate_json(m.model_dump_json()) == m


class TestComputeStatus:
    def test_verified(self) -> None:
        assert compute_status(built=True, tests_passed=True, diffs=[_clean_diff()]) == "VERIFIED"

    def test_build_failure_needs_human(self) -> None:
        assert (
            compute_status(built=False, tests_passed=True, diffs=[_clean_diff()]) == "NEEDS_HUMAN"
        )

    def test_dirty_diff_is_mismatch(self) -> None:
        diffs = [_clean_diff(), _dirty_diff()]
        assert compute_status(built=True, tests_passed=True, diffs=diffs) == "MISMATCH"

    def test_failed_tests_is_mismatch(self) -> None:
        assert compute_status(built=True, tests_passed=False, diffs=[_clean_diff()]) == "MISMATCH"

    def test_no_diffs_is_not_verified(self) -> None:
        assert compute_status(built=True, tests_passed=True, diffs=[]) == "MISMATCH"
