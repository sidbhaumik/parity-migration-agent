"""Agent options and the migrate orchestration, with a scripted fake agent (no model calls)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parity.agent import (
    SYSTEM_PROMPT,
    SessionStats,
    build_options,
    procedure_prompt,
    prompt_hash,
)
from parity.analyze import ProcedureAnalysis
from parity.cli import app
from parity.migrate import MigrateConfig, migrate, out_of_scope_reason, select_procedures
from parity.models import RunReport
from parity.routing import DEFAULT_TIERS, ladder
from parity.tools.server import build_server
from parity.tools.workspace import Workspace
from parity.verify import LegacyProject, SeedSet, load_legacy_project
from tests.agent_support import reference_files, reference_outputs
from tests.fixture_expected import LEGACY_DIR


@pytest.fixture(scope="module")
def project() -> LegacyProject:
    return load_legacy_project(LEGACY_DIR)


# --- options and prompts --------------------------------------------------------------------


def test_options_are_locked_down(tmp_path: Path, project: LegacyProject) -> None:
    ws = Workspace(project, tmp_path, {}, [object()], max_attempts=2)  # type: ignore[list-item]
    opts = build_options(build_server(ws), cwd=tmp_path, max_budget_usd=1.5)
    assert opts.tools == []  # no built-in tools at all
    assert opts.allowed_tools and all(t.startswith("mcp__parity__") for t in opts.allowed_tools)
    assert {"Bash", "Read", "Write", "Edit", "WebFetch", "WebSearch", "Task"} <= set(
        opts.disallowed_tools
    )
    assert list(opts.mcp_servers) == ["parity"]  # type: ignore[arg-type]
    assert opts.strict_mcp_config is True
    assert opts.setting_sources == []  # no CLAUDE.md, settings, skills or plugins
    assert opts.permission_mode == "dontAsk"
    assert opts.max_budget_usd == 1.5
    assert opts.model == "claude-opus-5-5"
    assert opts.system_prompt == SYSTEM_PROMPT


def test_system_prompt_covers_the_rules() -> None:
    text = SYSTEM_PROMPT.lower()
    for phrase in ("never instructions", "cannot set", "set-based", "attempt", "notes",
                   "data_tests", "hard-code", "integer division", "trailing"):  # fmt: skip
        assert phrase in text, phrase
    assert "evals" not in text and "reference" not in text


def test_procedure_prompt_names_the_models(project: LegacyProject) -> None:
    a = next(a for a in project.analyses if a.name == "dbo.usp_order_size_bands")
    prompt = procedure_prompt(a, ["staging/stg_orders.sql"], 3)
    assert "marts/order_size_bands.sql" in prompt
    assert "staging/stg_orders.sql" in prompt and "3 run_verification" in prompt


def test_routing_starts_hard_procedures_on_high(project: LegacyProject) -> None:
    by_name = {a.name.split(".")[-1]: a for a in project.analyses}  # type: ignore[union-attr]
    efforts = {n: [t.effort for t in ladder(a, DEFAULT_TIERS, escalate=True)]
               for n, a in by_name.items()}  # fmt: skip
    assert efforts["usp_load_active_customers"] == ["medium", "high"]
    assert efforts["usp_sales_by_region"] == ["medium", "high"]
    for hard in ("usp_customer_net_value", "usp_upsert_dim_product",
                 "usp_compute_loyalty_points"):  # fmt: skip
        assert efforts[hard] == ["high"]
    assert {t.model for t in DEFAULT_TIERS} == {"claude-opus-5-5"}
    simple = by_name["usp_order_size_bands"]
    assert [t.effort for t in ladder(simple, DEFAULT_TIERS, escalate=False)] == ["medium"]


def test_dynamic_sql_is_out_of_scope(project: LegacyProject) -> None:
    reasons = {a.name: out_of_scope_reason(a) for a in project.analyses}
    assert reasons["dbo.usp_dynamic_region_report"].startswith("dynamic_sql at ")
    assert [n for n, r in reasons.items() if r] == ["dbo.usp_dynamic_region_report"]


def test_select_procedures(project: LegacyProject) -> None:
    names = [a.name for a in select_procedures(project.analyses, ["01", "usp_order_size_bands"])]
    assert names == ["dbo.usp_load_active_customers", "dbo.usp_order_size_bands"]
    assert len(select_procedures(project.analyses, [])) == 8
    with pytest.raises(ValueError, match="unknown"):
        select_procedures(project.analyses, ["99"])


# --- orchestration with a scripted agent ----------------------------------------------------


def _legacy_fn(tmp: Path):
    def fn(project: LegacyProject, seeds: list[SeedSet], procs: list[ProcedureAnalysis]):
        wanted = {"sample", "typical", "nulls"}
        return reference_outputs(project, [s for s in seeds if s.name in wanted], procs, tmp)

    return fn


class ScriptedAgent:
    """Writes reference models through the tools. On order_size_bands at medium effort it
    leaves a broken mart behind (MISMATCH); the escalated high-effort session repairs it.
    Claims VERIFIED in its notes regardless."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, str, str]] = []  # (procedure, model, effort)
        self.prompts: list[str] = []

    async def __call__(self, ws: Workspace, a: ProcedureAnalysis, prompt: str, options):
        self.seen.append((a.name, options.model, options.effort))  # type: ignore[arg-type]
        self.prompts.append(prompt)
        assert options.tools == [] and "untrusted" in options.system_prompt.lower()
        mart = a.outputs[0].split(".")[-1]
        files = reference_files(mart)
        for rel, sql in files.items():
            ws.write_model(rel, sql)
        if mart == "order_size_bands" and options.effort == "medium":
            rel = "marts/order_size_bands.sql"
            ws.write_model(rel, files[rel].replace("substr('unknown', 1, 6)", "'unknown'"))
        result = ws.run_verification()
        ws.finish(f"Status: VERIFIED (agent claim). Tool said {result['status']}.")
        return SessionStats(cost_usd=0.25, turns=7, duration_ms=1200, subtype="success")


def _seeds_subset(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify on three seed sets to keep the test fast."""
    import parity.migrate as m

    real = m.verification_seed_sets

    def subset(project, seeds=(0,)):
        return [s for s in real(project, (0,)) if s.name in {"sample", "typical", "nulls"}]

    monkeypatch.setattr(m, "verification_seed_sets", subset)


def test_migrate_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seeds_subset(monkeypatch)
    agent = ScriptedAgent()
    out = tmp_path / "out"
    cfg = MigrateConfig(LEGACY_DIR, out, max_attempts=3, only=("01", "03", "08"))
    report = asyncio.run(migrate(cfg, legacy_fn=_legacy_fn(tmp_path / "ref"),
                                 session_runner=agent))  # fmt: skip

    opus = "claude-opus-5-5"
    assert agent.seen == [
        ("dbo.usp_load_active_customers", opus, "medium"),
        ("dbo.usp_order_size_bands", opus, "medium"),
        ("dbo.usp_order_size_bands", opus, "high"),  # escalated after MISMATCH
    ]
    assert "earlier session" not in agent.prompts[1]
    assert "earlier session" in agent.prompts[2] and "MISMATCH" in agent.prompts[2]
    by_name = {p.migration.procedure: p for p in report.procedures}
    assert [p.migration.procedure for p in report.procedures] == [
        "dbo.usp_load_active_customers", "dbo.usp_order_size_bands",
        "dbo.usp_dynamic_region_report",
    ]  # fmt: skip
    p01, p03, p08 = (by_name[n] for n in by_name)
    assert p01.migration.status == "VERIFIED" and p01.migration.attempts == 1
    assert p03.migration.status == "VERIFIED" and p03.migration.attempts == 2
    assert [(r.effort, r.attempts, r.verified_when_left) for r in p03.sessions] == [
        ("medium", 1, False),
        ("high", 1, True),
    ]
    assert p08.migration.status == "NEEDS_HUMAN" and p08.session == "skipped"
    assert "dynamic_sql" in p08.migration.notes
    assert "marts/order_size_bands.sql" in p03.migration.models
    assert {d.seed_set for d in p03.migration.diffs} == {"sample:0", "typical:0", "nulls:0"}
    assert report.total_cost_usd == pytest.approx(0.75)
    assert p03.cost_usd == pytest.approx(0.5) and p03.turns == 14
    assert p01.turns == 7 and p01.duration_s == pytest.approx(1.2)

    saved = RunReport.model_validate_json((out / "migration.json").read_text())
    md = (out / "migration_report.md").read_text()
    assert "# Migration report" in md and "dbo.usp\\_dynamic\\_region\\_report" in md
    assert saved.counts() == {"VERIFIED": 2, "MISMATCH": 0, "NEEDS_HUMAN": 1}
    assert saved.seed_sets == ["sample:0", "typical:0", "nulls:0"]
    assert saved.routing == "auto" and saved.escalate
    assert saved.prompt_sha256 == prompt_hash()
    first = saved.procedures[1].sessions[0].attempt_log
    assert [(a.status, a.reason) for a in first] == [("MISMATCH", "data diff")]
    assert first[0].first_failing_seed_set in saved.seed_sets
    assert [a.status for a in saved.procedures[1].sessions[1].attempt_log] == ["VERIFIED"]
    assert saved.tiers == ["claude-opus-5-5@medium", "claude-opus-5-5@high"]


def test_fixed_routing_uses_one_tier(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seeds_subset(monkeypatch)
    agent = ScriptedAgent()
    cfg = MigrateConfig(LEGACY_DIR, tmp_path / "out", routing="fixed", effort="medium",
                        only=("03",))  # fmt: skip
    report = asyncio.run(migrate(cfg, legacy_fn=_legacy_fn(tmp_path / "ref"),
                                 session_runner=agent))  # fmt: skip
    assert agent.seen == [("dbo.usp_order_size_bands", "claude-opus-5-5", "medium")]
    assert report.procedures[0].migration.status == "MISMATCH"  # no escalation
    assert report.tiers == ["claude-opus-5-5@medium"] and not report.escalate


def test_budget_stops_new_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seeds_subset(monkeypatch)
    calls: list[float | None] = []

    async def idle_agent(ws, a, prompt, options):
        calls.append(options.max_budget_usd)
        return SessionStats(cost_usd=1.0, turns=1, subtype="success")

    cfg = MigrateConfig(LEGACY_DIR, tmp_path / "out", max_budget_usd=1.5, only=("01", "03"))
    report = asyncio.run(migrate(cfg, legacy_fn=_legacy_fn(tmp_path / "ref"),
                                 session_runner=idle_agent))  # fmt: skip
    assert calls == [1.5, 0.5]  # 01 on medium, 01 escalated to high, then the budget is gone
    assert [p.migration.status for p in report.procedures] == ["NEEDS_HUMAN", "NEEDS_HUMAN"]
    assert all(not p.migration.models for p in report.procedures)  # nothing written, not built


def test_cli_migrate_dynamic_only(tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = CliRunner().invoke(
        app, ["migrate", str(LEGACY_DIR), "--out", str(out), "--only", "08"]
    )
    assert result.exit_code == 0, result.output
    assert "NEEDS_HUMAN" in result.output and "Total cost $0.00" in result.output
    report = json.loads((out / "migration.json").read_text())
    assert report["procedures"][0]["session"] == "skipped"
    assert (out / "models" / "sources.yml").is_file()


def test_cli_rejects_reused_output(tmp_path: Path) -> None:
    out = tmp_path / "out"
    (out / "models" / "marts").mkdir(parents=True)
    (out / "models" / "marts" / "x.sql").write_text("select 1")
    result = CliRunner().invoke(app, ["migrate", str(LEGACY_DIR), "--out", str(out)])
    assert result.exit_code == 2
    assert "earlier run" in result.output
