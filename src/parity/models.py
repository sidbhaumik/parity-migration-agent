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


class AttemptRecord(BaseModel):
    """One run_verification call: its computed status and what failed first."""

    model_config = ConfigDict(extra="forbid")

    status: Status
    first_failing_seed_set: str | None = None  # None when VERIFIED
    reason: str = ""  # "not built", "dbt tests failed" or "data diff"


class SessionRecord(BaseModel):
    """One agent session on one procedure (a procedure has several when it escalates)."""

    model_config = ConfigDict(extra="forbid")

    model: str
    effort: str
    cost_usd: float = Field(default=0.0, ge=0)
    turns: int = Field(default=0, ge=0)
    duration_s: float = Field(default=0.0, ge=0)
    attempts: int = Field(default=0, ge=0)
    outcome: str = "not_run"  # SDK result subtype or "exception"
    verified_when_left: bool = False  # last verification VERIFIED, nothing written after
    attempt_log: list[AttemptRecord] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ProcedureRun(BaseModel):
    """One procedure in a migration run: the migration plus what its sessions cost."""

    model_config = ConfigDict(extra="forbid")

    migration: Migration
    cost_usd: float = Field(default=0.0, ge=0)  # totals over sessions
    turns: int = Field(default=0, ge=0)
    duration_s: float = Field(default=0.0, ge=0)
    session: str = "not_run"  # last session's outcome, "skipped" or "budget_exhausted"
    sessions: list[SessionRecord] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)  # final verification errors
    # seed sets with nothing to compare because the legacy procedure itself failed on them
    skipped_seed_sets: list[str] = Field(default_factory=list)


class RunReport(BaseModel):
    """Everything `parity migrate` produced, written to migration.json."""

    model_config = ConfigDict(extra="forbid")

    parity_version: str
    routing: str  # "auto" (analyzer-chosen tier, escalation) or "fixed"
    escalate: bool
    tiers: list[str]  # "model@effort", lowest first
    prompt_sha256: str = "unknown"  # first 16 hex digits of the system prompt's sha256
    started_at: str  # ISO 8601, UTC
    wall_seconds: float = Field(ge=0)
    max_attempts: int = Field(ge=1)
    max_budget_usd: float | None = None
    total_cost_usd: float = Field(ge=0)
    seed_sets: list[str]
    comparison_rules: list[str]
    procedures: list[ProcedureRun]

    def counts(self) -> dict[str, int]:
        out = {"VERIFIED": 0, "MISMATCH": 0, "NEEDS_HUMAN": 0}
        for p in self.procedures:
            out[p.migration.status] += 1
        return out
