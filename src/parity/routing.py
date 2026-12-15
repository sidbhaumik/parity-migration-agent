"""Choose which model and effort migrate a procedure, from the analysis (no LLM).

`auto` routing starts procedures with no hard constructs on the lowest tier and anything the
analyzer flags (temp tables, MERGE, cursors, loops, suspicious comments) on the top tier. The
default tiers are one model, Opus 5.5, at medium then high effort. With escalation, a procedure
that is not VERIFIED after a session gets a fresh session one tier up. This is safe only
because the status is computed by the verifier: a lower tier can waste tokens but cannot
produce a false VERIFIED.
"""

from __future__ import annotations

from typing import Literal

from claude_agent_sdk.types import EffortLevel
from pydantic import BaseModel, ConfigDict

from parity.analyze import ProcedureAnalysis

Routing = Literal["auto", "fixed"]


class Tier(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    effort: EffortLevel

    @property
    def label(self) -> str:
        return f"{self.model}@{self.effort}"


# Lowest first. One model, two effort levels: escalating keeps the model the same.
# Unmeasured defaults: Phase 6 evals should compare cost per VERIFIED procedure.
DEFAULT_TIERS: tuple[Tier, ...] = (
    Tier(model="claude-opus-5-5", effort="medium"),
    Tier(model="claude-opus-5-5", effort="high"),
)


# Constructs reported for the reader that do not make a procedure harder to migrate.
# A clock is handled by declared comparison rules; an extra result set is not compared.
ADVISORY = frozenset({"top_order_by", "clock", "result_set"})


def start_tier(analysis: ProcedureAnalysis, tiers: tuple[Tier, ...]) -> int:
    """Index of the tier a procedure starts on: the top one if the analyzer flagged any hard
    construct, else the lowest."""
    if not tiers:
        raise ValueError("at least one tier is needed")
    hard = [c for c in analysis.constructs if c.kind not in ADVISORY]
    return len(tiers) - 1 if hard else 0


def ladder(analysis: ProcedureAnalysis, tiers: tuple[Tier, ...], *, escalate: bool) -> list[Tier]:
    """The tiers a procedure may use, in order."""
    first = start_tier(analysis, tiers)
    return list(tiers[first:]) if escalate else [tiers[first]]
