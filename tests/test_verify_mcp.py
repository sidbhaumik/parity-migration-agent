"""`parity verify`, the MCP server's tools and the GitHub Action's files."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from parity.cli import app
from parity.mcp_server import ParityTools, ServerConfig, ToolInputError
from parity.verify import LegacyOutputs
from parity.verify_run import (
    check_models,
    parse_fail_on,
    verify_models,
    write_verify_reports,
)

REPO = Path(__file__).resolve().parent.parent
LEGACY = REPO / "fixtures" / "legacy"
SAMPLE = REPO / "docs" / "sample"
MUTANT_FROM = "left('unknown', 6)"


def _copy_sample(dest: Path) -> Path:
    shutil.copytree(SAMPLE / "models", dest / "models")
    return dest


def _never(*_: object) -> LegacyOutputs:
    raise AssertionError("the legacy side should not run")


# --- parity verify: input checks ----------------------------------------------------------


def test_parse_fail_on() -> None:
    assert parse_fail_on("mismatch") == {"mismatch"}
    assert parse_fail_on(" MISMATCH, needs_human ") == {"mismatch", "needs_human"}
    for bad in ("", "verified", "mismatch,oops"):
        with pytest.raises(ValueError):
            parse_fail_on(bad)


def test_sample_models_pass_the_guard() -> None:
    assert check_models(SAMPLE / "models") == {}
    assert check_models(SAMPLE / "wwi" / "models") == {}


def test_guard_refuses_unsafe_model_files(tmp_path: Path) -> None:
    models = tmp_path / "models"
    (models / "marts").mkdir(parents=True)
    (models / "marts" / "a.sql").write_text("{% do run_query('drop table x') %} select 1")
    (models / "marts" / "b.yml").write_text("version: 2\nmacros: []\n")
    (models / "marts" / "c.py").write_text("def model(dbt, session): ...")
    (models / "marts" / "d.sql").symlink_to("/etc/hosts")
    (models / "sources.yml").write_text("anything: here")  # regenerated, never used
    errors = check_models(models)
    assert set(errors) == {"marts/a.sql", "marts/b.yml", "marts/c.py", "marts/d.sql"}


def test_verify_refuses_unsafe_models_before_running(tmp_path: Path) -> None:
    project = _copy_sample(tmp_path)
    (project / "models" / "marts" / "x.sql").write_text("{{ run_query('select 1') }}")
    with pytest.raises(ValueError, match="not allowed"):
        verify_models(project, LEGACY, legacy_fn=_never)


def test_missing_models_are_reported_not_run(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    report = verify_models(tmp_path, LEGACY, legacy_fn=_never)
    assert report.results == []
    assert len(report.no_models) == 7
    assert "dbo.usp_dynamic_region_report" in report.out_of_scope
    assert report.failed({"mismatch", "needs_human"}) == []


def test_cli_exit_codes_for_bad_input(tmp_path: Path) -> None:
    runner = CliRunner()
    no_models = runner.invoke(app, ["verify", str(tmp_path), "--legacy", str(LEGACY)])
    assert no_models.exit_code == 2 and "no models/" in no_models.output
    (tmp_path / "models").mkdir()
    bad_fail_on = runner.invoke(
        app, ["verify", str(tmp_path), "--legacy", str(LEGACY), "--fail-on", "verified"]
    )
    assert bad_fail_on.exit_code == 2


# --- parity verify on SQL Server ----------------------------------------------------------


@pytest.mark.mssql
def test_sample_verifies_and_mutant_mismatches(
    tmp_path: Path, legacy_outputs: LegacyOutputs
) -> None:
    def legacy_fn(*_: object) -> LegacyOutputs:
        return legacy_outputs

    good = verify_models(_copy_sample(tmp_path / "good"), LEGACY, only=["03"],
                         legacy_fn=legacy_fn)  # fmt: skip
    assert [r.status for r in good.results] == ["VERIFIED"]
    assert good.failed({"mismatch", "needs_human"}) == []

    # Re-verify in the same folder: a previous run's work files must not get in the way.
    bad_dir = tmp_path / "good"
    stale = bad_dir / ".parity" / "verify" / "run" / "stale.duckdb"
    assert stale.parent.is_dir()
    stale.write_text("left over")
    model = bad_dir / "models" / "marts" / "order_size_bands.sql"
    model.write_text(model.read_text().replace(MUTANT_FROM, "'unknown'"))
    bad = verify_models(bad_dir, LEGACY, only=["03"], legacy_fn=legacy_fn)
    assert [r.status for r in bad.results] == ["MISMATCH"]
    assert bad.failed({"mismatch"}) == ["dbo.usp_order_size_bands"]
    assert not stale.exists()
    j, m = write_verify_reports(bad, bad_dir)
    assert "MISMATCH" in m.read_text() and json.loads(j.read_text())["results"]


# --- MCP tools ----------------------------------------------------------------------------


@pytest.fixture
def tools(tmp_path: Path) -> ParityTools:
    root = tmp_path / "work"
    root.mkdir()
    return ParityTools(ServerConfig.build([LEGACY], [root]), legacy_fn=_never)


def test_server_config_validates(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a legacy folder"):
        ServerConfig.build([tmp_path], [tmp_path])
    with pytest.raises(ValueError, match="at least one root"):
        ServerConfig.build([LEGACY], [])
    with pytest.raises(ValueError, match="at least one legacy"):
        ServerConfig.build([], [tmp_path])
    with pytest.raises(ValueError, match="two legacy folders"):
        ServerConfig.build([LEGACY, LEGACY], [tmp_path])


def test_list_and_triage(tools: ParityTools) -> None:
    assert tools.list_legacy()["legacy"] == ["legacy"]
    t = tools.triage("legacy")
    assert t["procedures"] == 8
    assert t["verdicts"] == {"in scope": 7, "dynamic_sql": 1}
    with pytest.raises(ToolInputError, match="unknown legacy project"):
        tools.triage("../legacy")


def test_project_paths_are_confined_to_roots(tools: ParityTools, tmp_path: Path) -> None:
    root = tools.config.roots[0]
    (root / "run1" / "models").mkdir(parents=True)
    assert tools._project("run1") == (root / "run1").resolve()
    assert tools._project(str(root / "run1")) == (root / "run1").resolve()
    outside = tmp_path / "outside"
    (outside / "models").mkdir(parents=True)
    (root / "link").symlink_to(outside)
    for bad in (str(outside), "../outside", "link", "", "missing"):
        with pytest.raises(ToolInputError):
            tools._project(bad)


def test_project_inside_a_legacy_folder_is_refused() -> None:
    t = ParityTools(ServerConfig.build([LEGACY], [REPO / "fixtures"]))
    with pytest.raises(ToolInputError, match="inside a legacy folder"):
        t._project("legacy")


def test_verify_tool_without_models(tools: ParityTools) -> None:
    (tools.config.roots[0] / "run1" / "models").mkdir(parents=True)
    out = tools.verify("legacy", "run1")
    assert out["passed"] is True and out["counts"]["VERIFIED"] == 0
    assert len(out["no_models"]) == 7
    assert tools.get_report("run1")["no_models"] == out["no_models"]
    with pytest.raises(ToolInputError, match="fail-on"):
        tools.verify("legacy", "run1", fail_on="everything")


def test_verify_tool_refuses_unsafe_models(tools: ParityTools) -> None:
    models = tools.config.roots[0] / "run1" / "models"
    models.mkdir(parents=True)
    (models / "a.sql").write_text("{% set x = 1 %} select 1")
    with pytest.raises(ToolInputError, match="not allowed"):
        tools.verify("legacy", "run1")


def test_get_report_needs_a_report(tools: ParityTools) -> None:
    (tools.config.roots[0] / "run1").mkdir()
    with pytest.raises(ToolInputError, match="call verify first"):
        tools.get_report("run1")


def test_mcp_server_over_stdio(tmp_path: Path) -> None:
    """The real server, spoken to by the MCP client over stdio: tools listed, triage works,
    a refused call comes back as an error."""
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-c",
            "from parity.cli import app; app()",
            "mcp",
            "--legacy",
            str(LEGACY),
            "--root",
            str(tmp_path),
        ],  # fmt: skip
        env={**os.environ, "PYTHONPATH": str(REPO / "src")},
    )

    async def session() -> tuple[set[str], dict, bool]:
        async with stdio_client(params) as (read, write), ClientSession(read, write) as s:
            await s.initialize()
            names = {t.name for t in (await s.list_tools()).tools}
            triage = await s.call_tool("triage", {"legacy": "legacy"})
            refused = await s.call_tool("verify", {"legacy": "legacy", "project": "/etc"})
            is_error = getattr(refused, "is_error", None) or getattr(refused, "isError", False)
            reason = refused.content[0].text
            return names, json.loads(triage.content[0].text), is_error and "roots" in reason

    names, triage, refused = asyncio.run(asyncio.wait_for(session(), 120))
    assert names == {"list_legacy", "triage", "verify", "get_report"}
    assert triage["verdicts"]["in scope"] == 7
    assert refused


# --- GitHub Action files ------------------------------------------------------------------


def test_action_definition() -> None:
    action = yaml.safe_load((REPO / "action.yml").read_text())
    assert action["runs"]["using"] == "composite"
    assert {"models", "legacy", "fail-on"} <= set(action["inputs"])
    assert action["inputs"]["fail-on"]["default"] == "mismatch"
    steps = " ".join(s.get("run", "") for s in action["runs"]["steps"])
    assert "parity verify" in steps and "GITHUB_STEP_SUMMARY" in steps
    assert "::add-mask::" in steps  # the per-run SA password never shows in logs
    for step in action["runs"]["steps"]:  # inputs reach shell only through env
        assert "${{ inputs." not in step.get("run", "")


def test_action_self_test_plants_a_bug_that_exists() -> None:
    wf = yaml.safe_load((REPO / ".github" / "workflows" / "action-test.yml").read_text())
    assert set(wf["jobs"]) == {"passes", "fails"}
    assert MUTANT_FROM in (SAMPLE / "models" / "marts" / "order_size_bands.sql").read_text()
