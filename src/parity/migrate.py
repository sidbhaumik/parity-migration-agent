"""`parity migrate`: scaffold the output project, run one agent session per procedure, then
re-verify every procedure on the files on disk and write migration.json.

Statuses come only from the final verification (`compute_status` over the diffs). A
procedure with a construct the static pipeline cannot verify (dynamic SQL) goes straight to
NEEDS_HUMAN without a model call; so does one the budget did not reach.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions
from claude_agent_sdk.types import EffortLevel

from parity import __version__
from parity.agent import (
    DEFAULT_EFFORT,
    DEFAULT_MAX_TURNS,
    DEFAULT_MODEL,
    SessionStats,
    build_options,
    procedure_prompt,
    prompt_hash,
    run_session,
)
from parity.analyze import ProcedureAnalysis
from parity.models import Migration, ProcedureRun, RunReport, SessionRecord
from parity.report.writer import write_reports
from parity.routing import DEFAULT_TIERS, Routing, Tier, ladder
from parity.tools.project import scaffold
from parity.tools.server import build_server
from parity.tools.workspace import Workspace
from parity.verify.mssql import MssqlSettings, require_reachable
from parity.verify.seeds import SeedSet
from parity.verify.verifier import (
    LegacyOutputs,
    LegacyProject,
    VerificationResult,
    load_legacy_project,
    run_legacy,
    verification_seed_sets,
)

OUT_OF_SCOPE = {
    "dynamic_sql": "builds and executes SQL from strings at run time; the statements it can "
    "produce cannot be analysed or verified statically",
    "random": "uses random values (RAND, NEWID, ...), so its output differs on every run and "
    "cannot be compared row by row",
    "ddl": "creates, changes or drops database objects or permissions; that is deployment "
    "work, not data that a dbt model produces",
    "calls_procedure": "calls another procedure, whose effects belong to its output; Parity "
    "migrates one procedure at a time",
    "environment": "depends on who runs it (login, user, session context), not only on the data",
}
NO_TABLE_OUTPUT = {
    "result_set": "returns its result as rows to the caller and writes no tables; Parity "
    "compares only tables a procedure writes",
    "none": "writes no tables and returns no rows, so there is nothing to compare",
}

SessionRunner = Callable[
    [Workspace, ProcedureAnalysis, str, ClaudeAgentOptions], Awaitable[SessionStats]
]
LegacyFn = Callable[[LegacyProject, list[SeedSet], list[ProcedureAnalysis]], LegacyOutputs]
Log = Callable[[str], None]


@dataclass(frozen=True)
class MigrateConfig:
    legacy_dir: Path
    out_dir: Path
    max_attempts: int = 3
    max_budget_usd: float | None = None
    routing: Routing = "auto"
    escalate: bool = True  # auto routing only
    tiers: tuple[Tier, ...] = DEFAULT_TIERS  # auto routing, lowest first
    model: str = DEFAULT_MODEL  # fixed routing
    effort: EffortLevel = DEFAULT_EFFORT  # fixed routing
    max_turns: int = DEFAULT_MAX_TURNS
    only: tuple[str, ...] = ()  # procedure names, bare names or file prefixes such as "01"
    seeds: tuple[int, ...] = (0, 1)
    verbose: bool = False  # log each model write, dbt build and verification attempt

    def ladder(self, analysis: ProcedureAnalysis) -> list[Tier]:
        if self.routing == "fixed":
            return [Tier(model=self.model, effort=self.effort)]
        return ladder(analysis, self.tiers, escalate=self.escalate)

    def tier_labels(self) -> list[str]:
        if self.routing == "fixed":
            return [Tier(model=self.model, effort=self.effort).label]
        return [t.label for t in self.tiers]


def out_of_scope_reason(analysis: ProcedureAnalysis) -> str | None:
    """Why Parity will not migrate this procedure, decided without a model; None if in scope."""
    for c in analysis.constructs:
        if c.kind in OUT_OF_SCOPE:
            return f"{c.kind} at {c.location}: {OUT_OF_SCOPE[c.kind]}"
    if not analysis.outputs:
        rows = next((c for c in analysis.constructs if c.kind == "result_set"), None)
        if rows:
            return f"result_set at {rows.location}: {NO_TABLE_OUTPUT['result_set']}"
        return f"no_outputs: {NO_TABLE_OUTPUT['none']}"
    return None


def select_procedures(
    analyses: Sequence[ProcedureAnalysis], only: Sequence[str]
) -> list[ProcedureAnalysis]:
    ordered = sorted((a for a in analyses if a.name), key=lambda a: a.path)
    if not only:
        return ordered

    def matches(a: ProcedureAnalysis, want: str) -> bool:
        stem = Path(a.path).stem
        return want in (a.name, (a.name or "").split(".")[-1], stem) or stem.startswith(f"{want}_")

    picked = [a for a in ordered if any(matches(a, w) for w in only)]
    unknown = [w for w in only if not any(matches(a, w) for a in ordered)]
    if unknown:
        raise ValueError(f"unknown procedures: {unknown}")
    return picked


def legacy_from_mssql(
    project: LegacyProject, seeds: list[SeedSet], procedures: list[ProcedureAnalysis]
) -> LegacyOutputs:
    settings = MssqlSettings.from_env()
    require_reachable(settings)
    return run_legacy(settings, project, seeds, procedures)


async def migrate(
    cfg: MigrateConfig,
    *,
    legacy_fn: LegacyFn | None = None,
    session_runner: SessionRunner | None = None,
    log: Log = lambda _: None,
) -> RunReport:
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    clock = time.monotonic()
    project = load_legacy_project(cfg.legacy_dir)
    procedures = select_procedures(project.analyses, cfg.only)
    skipped = {a.name: r for a in procedures if (r := out_of_scope_reason(a))}
    in_scope = [a for a in procedures if a.name not in skipped]
    seeds = verification_seed_sets(project, cfg.seeds)

    scaffold(cfg.out_dir, project.input_tables)
    log(f"Running {len(in_scope)} legacy procedures on {len(seeds)} seed sets...")
    legacy = (legacy_fn or legacy_from_mssql)(project, seeds, in_scope) if in_scope else {}
    on_event = (lambda m: log(f"  {m}")) if cfg.verbose else None
    ws = Workspace(project, cfg.out_dir, legacy, seeds, max_attempts=cfg.max_attempts,
                   on_event=on_event)  # fmt: skip
    agent_dir = ws.work_dir / "agent"
    agent_dir.mkdir(parents=True, exist_ok=True)

    async def default_runner(
        _ws: Workspace, _a: ProcedureAnalysis, prompt: str, options: ClaudeAgentOptions
    ) -> SessionStats:
        return await run_session(prompt, options, log)

    runner = session_runner or default_runner
    sessions: dict[str, list[SessionRecord]] = {}
    spent = 0.0
    for a in in_scope:
        name: str = a.name  # type: ignore[assignment]
        for i, tier in enumerate(cfg.ladder(a)):
            remaining = None if cfg.max_budget_usd is None else cfg.max_budget_usd - spent
            if remaining is not None and remaining <= 0:
                log(f"{name}: budget exhausted, no session on {tier.label}")
                break
            handover = ws.handover(name) if i > 0 else None
            log(f"{name}: agent session on {tier.label}")
            ws.begin(name)
            options = build_options(
                build_server(ws),
                cwd=agent_dir,
                model=tier.model,
                effort=tier.effort,
                max_turns=cfg.max_turns,
                max_budget_usd=remaining,
            )
            prompt = procedure_prompt(
                a, ws.model_files(), cfg.max_attempts, handover, project=project
            )
            s = await runner(ws, a, prompt, options)
            spent += s.cost_usd
            st = ws.state[name]
            sessions.setdefault(name, []).append(
                SessionRecord(
                    model=tier.model,
                    effort=tier.effort,
                    cost_usd=round(s.cost_usd, 4),
                    turns=s.turns,
                    duration_s=round(s.duration_ms / 1000, 1),
                    attempts=st.session_attempts,
                    outcome=s.subtype,
                    verified_when_left=st.verified_as_left,
                    attempt_log=list(st.session_log),
                    errors=s.errors,
                )
            )
            if not st.notes and s.final_text:
                st.notes = s.final_text[:2000]
            log(f"{name}: {s.subtype}, ${s.cost_usd:.2f}, {s.turns} turns, "
                f"{'VERIFIED' if st.verified_as_left else 'not verified'} when left")  # fmt: skip
            if st.verified_as_left:
                break

    log("Final verification of every migrated procedure...")
    final = {r.procedure: r for r in ws.final_verification()}
    runs = [_procedure_run(a, ws, final, sessions, skipped) for a in procedures]
    report = RunReport(
        parity_version=__version__,
        routing=cfg.routing,
        escalate=cfg.escalate and cfg.routing == "auto",
        tiers=cfg.tier_labels(),
        prompt_sha256=prompt_hash(),
        started_at=started_at,
        wall_seconds=round(time.monotonic() - clock, 1),
        max_attempts=cfg.max_attempts,
        max_budget_usd=cfg.max_budget_usd,
        total_cost_usd=round(spent, 4),
        seed_sets=[s.label for s in seeds],
        comparison_rules=ws.rules.describe() + declared_rules(project),
        procedures=runs,
    )
    write_reports(report, cfg.out_dir)
    return report


def _procedure_run(
    a: ProcedureAnalysis,
    ws: Workspace,
    final: dict[str, VerificationResult],
    sessions: dict[str, list[SessionRecord]],
    skipped: dict[str | None, str],
) -> ProcedureRun:
    name = a.name or a.path
    if name in skipped:
        return ProcedureRun(
            migration=Migration(
                procedure=name,
                status="NEEDS_HUMAN",
                constructs=a.constructs,
                notes=f"Not sent to the agent: {skipped[name]}.",
            ),
            session="skipped",
        )
    st = ws.state.get(name)
    records = sessions.get(name, [])
    result = final.get(name)
    if st is None or not records or result is None:
        return ProcedureRun(
            migration=Migration(
                procedure=name,
                status="NEEDS_HUMAN",
                constructs=a.constructs,
                notes="Not migrated: the run budget was spent before this procedure started.",
            ),
            session="budget_exhausted",
        )
    return ProcedureRun(
        migration=Migration(
            procedure=name,
            status=result.status,
            models=st.written,
            constructs=a.constructs,
            diffs=result.diffs,
            attempts=st.attempts,
            notes=st.notes,
        ),
        cost_usd=round(sum(r.cost_usd for r in records), 4),
        turns=sum(r.turns for r in records),
        duration_s=round(sum(r.duration_s for r in records), 1),
        session=records[-1].outcome,
        sessions=records,
        errors=result.errors[:20],
        skipped_seed_sets=result.skipped,
    )


def declared_rules(project: LegacyProject) -> list[str]:
    """The legacy folder's parity.toml declarations, as report lines."""
    cfg = project.config
    lines = list(cfg.describe())
    for table, rules in sorted(cfg.compare.items()):
        lines += [f"{table}: {note}" for note in rules.describe()]
    return lines
