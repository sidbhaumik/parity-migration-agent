"""Core data models shared by the analyzer, verifier, agent tools and report writers.

The status of a migration is never chosen by the agent: `compute_status` derives it from
build/test results and the data diffs, and `Migration` rejects a VERIFIED status that the
diffs do not support.
"""

from __future__ import annotations

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Status = Literal["VERIFIED", "MISMATCH", "NEEDS_HUMAN"]

MAX_SAMPLE_ROWS = 10


class Construct(BaseModel):
    """A hard-to-migrate T-SQL construct found by the analyzer, with its location."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str = Field(min_length=1)  # "cursor", "dynamic_sql", "merge", "try_catch", ...
    path: str = Field(min_length=1)
    line: int = Field(ge=1)

    @property
    def location(self) -> str:
        return f"{self.path}:{self.line}"


class DiffResult(BaseModel):
    """Legacy vs target comparison of one output table on one seed dataset."""

    model_config = ConfigDict(extra="forbid")

    seed_set: str = Field(min_length=1)  # "typical", "nulls", "duplicates", ...
    table: str = Field(min_length=1)
    legacy_rows: int = Field(ge=0)
    target_rows: int = Field(ge=0)
    mismatched_rows: int = Field(ge=0)
    sample: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_SAMPLE_ROWS)
    clean: bool
    key: list[str] = Field(default_factory=list)  # columns rows were matched on; [] = multiset
    rules: list[str] = Field(default_factory=list)  # comparison rules applied, for the report
    schema_mismatches: list[str] = Field(default_factory=list)  # missing/unexpected columns
    aggregate_mismatches: list[str] = Field(default_factory=list)  # per-column diagnostics

    @model_validator(mode="after")
    def _clean_matches_counts(self) -> Self:
        consistent = (
            self.mismatched_rows == 0
            and self.legacy_rows == self.target_rows
            and not self.schema_mismatches
        )
        if self.clean != consistent:
            raise ValueError(
                "clean must be true exactly when mismatched_rows == 0, row counts match "
                "and the schemas agree"
            )
        if self.clean and self.sample:
            raise ValueError("a clean diff cannot carry mismatch samples")
        return self


class Migration(BaseModel):
    """The outcome of migrating one legacy procedure."""

    model_config = ConfigDict(extra="forbid")

    procedure: str = Field(min_length=1)
    status: Status
    models: list[str] = Field(default_factory=list)  # dbt model paths written
    constructs: list[Construct] = Field(default_factory=list)
    diffs: list[DiffResult] = Field(default_factory=list)
    attempts: int = Field(default=0, ge=0)
    notes: str = ""  # agent's explanation of semantic choices

    @model_validator(mode="after")
    def _verified_needs_clean_diffs(self) -> Self:
        if self.status == "VERIFIED" and (not self.diffs or not all(d.clean for d in self.diffs)):
            raise ValueError("VERIFIED requires at least one diff and every diff clean")
        return self


def compute_status(*, built: bool, tests_passed: bool, diffs: list[DiffResult]) -> Status:
    """Derive the status from evidence. Only the verifier calls this; the agent cannot."""
    if not built:
        return "NEEDS_HUMAN"
    if tests_passed and diffs and all(d.clean for d in diffs):
        return "VERIFIED"
    return "MISMATCH"
