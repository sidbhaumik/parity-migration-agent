"""Sort a folder of procedures into in scope and out of scope, with no model and no database.

`parity triage LEGACY_DIR` answers the first question of a migration: how much of this
estate can be migrated and verified at all, and why not the rest. It uses the same rules as
`parity migrate`, which sends out-of-scope procedures to NEEDS_HUMAN without a model call.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from parity.analyze import ProcedureAnalysis
from parity.migrate import OUT_OF_SCOPE, out_of_scope_reason
from parity.report.markdown import md
from parity.routing import ADVISORY

IN_SCOPE = "in scope"


@dataclass(frozen=True)
class TriageRow:
    procedure: str
    path: str
    lines: int
    verdict: str  # IN_SCOPE, or the out-of-scope rule ("dynamic_sql", "result_set", ...)
    reason: str  # empty when in scope
    hard: tuple[str, ...]  # constructs that make an in-scope procedure harder
    advisory: tuple[str, ...]
    blockers: tuple[str, ...] = ()  # every out-of-scope rule it breaks, not only the first


def triage(analyses: Sequence[ProcedureAnalysis]) -> list[TriageRow]:
    rows = []
    for a in analyses:
        reason = out_of_scope_reason(a)
        kinds = sorted({c.kind for c in a.constructs})
        lines = max((s.end_line for s in a.statements), default=0)
        rows.append(
            TriageRow(
                procedure=a.name or a.path,
                path=a.path,
                lines=lines,
                verdict=IN_SCOPE if reason is None else reason.split(" ", 1)[0].rstrip(":"),
                reason=reason or "",
                hard=tuple(k for k in kinds if k not in ADVISORY),
                advisory=tuple(k for k in kinds if k in ADVISORY),
                blockers=tuple(k for k in kinds if k in OUT_OF_SCOPE),
            )
        )
    return rows


def summary(rows: Sequence[TriageRow]) -> Counter[str]:
    return Counter(r.verdict for r in rows)


def blocker_counts(rows: Sequence[TriageRow]) -> Counter[str]:
    """How many procedures break each out-of-scope rule (one procedure may break several)."""
    return Counter(b for r in rows for b in r.blockers)


def render(rows: Sequence[TriageRow], title: str) -> str:
    """Markdown. Procedure names and paths come from legacy files, so they are escaped."""
    counts = summary(rows)
    total = len(rows)
    out = [f"# Triage: {md(title)}", "", f"{total} procedures. No model calls.", ""]
    out += ["| Verdict | Procedures | Share |", "|---|---|---|"]
    for verdict, n in sorted(counts.items(), key=lambda kv: (kv[0] != IN_SCOPE, -kv[1], kv[0])):
        out.append(f"| {md(verdict)} | {n} | {n / total:.0%} |")
    blockers = blocker_counts(rows)
    if blockers:
        out += ["", "Procedures breaking each rule (one procedure may break several):", ""]
        out += [f"- {md(k)}: {n}" for k, n in sorted(blockers.items(), key=lambda kv: -kv[1])]
    out += ["", "The verdict is the first rule broken, in source order.", ""]
    out += ["| Procedure | Lines | Verdict | Constructs | Advisory |", "|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (r.verdict != IN_SCOPE, r.verdict, r.procedure)):
        out.append(
            f"| {md(r.procedure)} | {r.lines} | {md(r.verdict)} | {md(', '.join(r.hard))} "
            f"| {md(', '.join(r.advisory))} |"
        )
    return "\n".join(out) + "\n"
