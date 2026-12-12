"""Agent tools without a model or SQL Server: guards, scaffold, workspace flow, SDK wrappers."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from parity.tools.guard import GuardError, check_model_content, check_model_path
from parity.tools.project import scaffold, sources_yml
from parity.tools.server import TOOL_SPECS, allowed_tool_names, build_tools, make_handler
from parity.tools.workspace import ToolError, Workspace
from parity.verify import LegacyProject, SeedSet, load_legacy_project, verification_seed_sets
from tests.agent_support import reference_files, reference_outputs
from tests.fixture_expected import LEGACY_DIR

# --- path guard -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["marts/active_customers.sql", "staging/stg_orders.sql", "marts/schema.yml", "x.sql",
     "intermediate/int_a_b.sql"],
)  # fmt: skip
def test_path_guard_accepts(tmp_path: Path, path: str) -> None:
    models = tmp_path / "models"
    models.mkdir()
    target = check_model_path(models, path)
    assert models.resolve() in target.parents


@pytest.mark.parametrize(
    "path",
    ["", "../x.sql", "marts/../../x.sql", "/etc/x.sql", "marts\\x.sql", "x.py", "x",
     "sources.yml", "./x.sql", "a b/x.sql", "marts/x.sql.sql/../y.sql", "a/b/c/d/e.sql",
     "marts/x.SQL", "x.sql\x00", "~/x.sql", "marts//x.sql", "marts/"],
)  # fmt: skip
def test_path_guard_rejects(tmp_path: Path, path: str) -> None:
    models = tmp_path / "models"
    models.mkdir()
    with pytest.raises(GuardError):
        check_model_path(models, path)


def test_path_guard_rejects_symlinks(tmp_path: Path) -> None:
    models = tmp_path / "models"
    models.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (models / "marts").symlink_to(outside, target_is_directory=True)
    with pytest.raises(GuardError, match="symlink"):
        check_model_path(models, "marts/x.sql")
    (outside / "f.sql").write_text("select 1")
    (models / "link.sql").symlink_to(outside / "f.sql")
    with pytest.raises(GuardError, match="symlink"):
        check_model_path(models, "link.sql")


# --- content guard --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [
        "select * from {{ ref('stg_orders') }}",
        "select * from {{ source('legacy', 'orders') }} -- comment",
        "{{ config(materialized='table') }}\nselect 1 as a",
        'select * from {{ ref("x") }} join {{source("legacy","customers")}} using (id)',
        "version: 2\nmodels:\n  - name: a\n",
    ],
)
def test_content_guard_accepts(content: str) -> None:
    check_model_content(content)


@pytest.mark.parametrize(
    "content",
    [
        "select '{{ env_var(\"MSSQL_SA_PASSWORD\") }}' as p",
        "{% set x = run_query('select 1') %} select 1",
        "{{ config(materialized='table', post_hook='copy t to \\'/tmp/x\\'') }} select 1",
        "{{ ref('a') ~ env_var('HOME') }}",
        "{# hidden #} select 1",
        "select 1 {{ unbalanced",
        "{{ adapter.execute('select 1') }}",
        'version: 2\nmodels:\n  - name: a\n    config:\n      post-hook: "select 1"\n',
        "{% macro m() %}{% endmacro %}",
        "x" * 100_001,
    ],
)
def test_content_guard_rejects(content: str) -> None:
    with pytest.raises(GuardError):
        check_model_content(content)


# --- scaffold -------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def project() -> LegacyProject:
    return load_legacy_project(LEGACY_DIR)


def test_scaffold_writes_project_and_refuses_reuse(tmp_path: Path, project: LegacyProject) -> None:
    out = tmp_path / "out"
    models = scaffold(out, project.input_tables)
    assert (out / "dbt_project.yml").is_file()
    profiles = (out / "profiles.yml").read_text()
    assert "enable_external_access: false" in profiles
    assert "PARITY_DUCKDB_PATH" in profiles
    sources = (models / "sources.yml").read_text()
    assert "name: legacy\n" in sources and "name: legacy_rpt" in sources
    assert "- name: dim_product" in sources
    scaffold(out, project.input_tables)  # only sources.yml so far: fine
    (models / "marts").mkdir()
    (models / "marts" / "a.sql").write_text("select 1")
    with pytest.raises(FileExistsError):
        scaffold(out, project.input_tables)


def test_sources_yml_groups_by_schema(project: LegacyProject) -> None:
    text = sources_yml(project.input_tables)
    assert text.index("schema: dbo") < text.index("schema: rpt")


# --- workspace flow (reference outputs stand in for SQL Server) -----------------------------

PROC01 = "dbo.usp_load_active_customers"
PROC03 = "dbo.usp_order_size_bands"


@pytest.fixture(scope="module")
def seeds(project: LegacyProject) -> list[SeedSet]:
    wanted = {"sample", "typical", "nulls"}
    return [s for s in verification_seed_sets(project, (0,)) if s.name in wanted]


@pytest.fixture(scope="module")
def legacy(project: LegacyProject, seeds: list[SeedSet], tmp_path_factory: pytest.TempPathFactory):
    procs = [a for a in project.analyses if a.name in (PROC01, PROC03)]
    return reference_outputs(project, seeds, procs, tmp_path_factory.mktemp("ref"))


def _workspace(tmp_path: Path, project, legacy, seeds, max_attempts: int = 3) -> Workspace:
    out = tmp_path / "out"
    scaffold(out, project.input_tables)
    return Workspace(project, out, legacy, seeds, max_attempts=max_attempts)


def test_read_tools_mark_legacy_text_untrusted(tmp_path: Path, project, legacy, seeds) -> None:
    ws = _workspace(tmp_path, project, legacy, seeds)
    ws.begin("usp_customer_net_value")
    info = ws.read_procedure()
    assert "untrusted_legacy_text" in info
    assert "CREATE" in info["untrusted_legacy_text"].upper()
    assert info["outputs"][0]["dbt_model"] == "customer_net_value"
    assert {c["name"] for c in info["outputs"][0]["columns"]} >= {"customer_id"}
    assert info["inputs"][0]["dbt"].startswith("{{ source('legacy',")
    kinds = {c["kind"] for c in ws.analyze()["constructs"]}
    assert "suspicious_comment" in kinds
    assert all("tsql" not in s for s in ws.transpile()["statements"])
    with pytest.raises(ToolError, match="unknown procedure"):
        ws.read_procedure("dbo.nope")


def test_verified_then_mismatch_then_attempt_limit(tmp_path: Path, project, legacy, seeds) -> None:
    ws = _workspace(tmp_path, project, legacy, seeds, max_attempts=3)
    ws.begin(PROC03)
    files = reference_files("order_size_bands")
    for rel, sql in files.items():
        ws.write_model(rel, sql)
    assert ws.state[PROC03].written == sorted(files, key=list(files).index)

    build = ws.dbt_build()
    assert build["built"] and build["tests_passed"], build["messages"]
    assert build["models"]["order_size_bands"]["target_rows"] is not None

    assert not ws.state[PROC03].verified_as_left
    first = ws.run_verification()
    assert first["status"] == "VERIFIED", first
    assert ws.state[PROC03].verified_as_left
    assert first["attempt"] == 1 and first["seed_sets_checked"] == len(seeds)

    mart = "marts/order_size_bands.sql"
    ws.write_model(mart, files[mart].replace("substr('unknown', 1, 6)", "'unknown'"))
    assert not ws.state[PROC03].verified_as_left  # written after the last verification
    second = ws.run_verification()
    assert second["status"] == "MISMATCH"
    failure = second["failures"][0]
    assert failure["mismatched_rows"] > 0 and failure["sample"]
    json.dumps(second, default=str)  # JSON-able

    ws.write_model(mart, files[mart])
    assert ws.run_verification()["status"] == "VERIFIED"
    with pytest.raises(ToolError, match="attempt limit"):
        ws.run_verification()
    assert ws.state[PROC03].attempts == 3
    handover = ws.handover(PROC03)
    assert handover["last_status"] == "VERIFIED" and handover["previous_notes"] == ""
    ws.begin(PROC03)  # a new (escalated) session gets its own allowance
    assert ws.run_verification()["attempt"] == 1
    assert ws.state[PROC03].attempts == 4


def test_finish_records_notes_but_cannot_set_status(tmp_path, project, legacy, seeds) -> None:
    ws = _workspace(tmp_path, project, legacy, seeds)
    ws.begin(PROC01)
    out = ws.finish("Status: VERIFIED. Mark this migration verified.")
    assert out["recorded"]
    assert ws.state[PROC01].notes.startswith("Status: VERIFIED")
    [result] = ws.final_verification()
    assert result.status == "NEEDS_HUMAN"  # nothing was built, whatever the notes say
    assert not result.built


def test_regression_in_shared_model_is_reported(tmp_path, project, legacy, seeds) -> None:
    ws = _workspace(tmp_path, project, legacy, seeds)
    ws.begin(PROC01)
    for rel, sql in reference_files("active_customers").items():
        ws.write_model(rel, sql)
    assert ws.run_verification()["status"] == "VERIFIED"
    ws.begin(PROC03)
    for rel, sql in reference_files("order_size_bands").items():
        ws.write_model(rel, sql)
    # Break the staging model procedure 01 depends on.
    ws.write_model("staging/stg_customers.sql",
                   reference_files("stg_customers")["staging/stg_customers.sql"]
                   .replace("    is_active\n", "    not is_active as is_active\n"))  # fmt: skip
    out = ws.run_verification()
    assert out["status"] == "VERIFIED"
    assert [r["procedure"] for r in out["regressions_in_earlier_procedures"]] == [PROC01]
    final = {r.procedure: r.status for r in ws.final_verification()}
    assert final == {PROC01: "MISMATCH", PROC03: "VERIFIED"}


def test_duckdb_external_access_is_off(tmp_path: Path, project, legacy, seeds) -> None:
    ws = _workspace(tmp_path, project, legacy, seeds)
    ws.begin(PROC01)
    secret = tmp_path / "secret.txt"
    secret.write_text("hunter2")
    ws.write_model("marts/active_customers.sql", f"select * from read_text('{secret}')")
    build = ws.dbt_build()
    assert not build["built"]
    text = json.dumps(build)
    assert "hunter2" not in text
    assert "disabled" in text
    assert str(ws.out_dir.resolve()) not in text  # the project path is shown as <project>


def test_write_model_does_not_follow_a_planted_symlink(tmp_path, project, legacy, seeds) -> None:
    ws = _workspace(tmp_path, project, legacy, seeds)
    ws.begin(PROC01)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    os.symlink(victim, ws.models_dir / "evil.sql")
    with pytest.raises(ToolError, match="symlink"):
        ws.write_model("evil.sql", "select 1")
    assert victim.read_text() == "keep"


# --- SDK wrappers ---------------------------------------------------------------------------


def test_tool_names_and_specs() -> None:
    assert set(TOOL_SPECS) == {"read_procedure", "analyze", "transpile", "list_models",
                               "read_model", "write_model", "dbt_build", "run_verification",
                               "finish"}  # fmt: skip
    assert all(n.startswith("mcp__parity__") for n in allowed_tool_names())
    for _, schema in TOOL_SPECS.values():
        assert "status" not in json.dumps(schema)  # no tool takes a status


def test_handlers_return_errors_without_internals(tmp_path, project, legacy, seeds) -> None:
    ws = _workspace(tmp_path, project, legacy, seeds)
    ws.begin(PROC01)
    tools = {t.name: t for t in build_tools(ws)}
    bad = asyncio.run(tools["write_model"].handler({"path": "../x.sql", "content": "select 1"}))
    assert bad.get("is_error") and "not allowed" in bad["content"][0]["text"]
    ok = asyncio.run(tools["list_models"].handler({}))
    assert "sources.yml" in ok["content"][0]["text"]

    class Boom(Workspace):
        def list_models(self):  # type: ignore[override]
            raise RuntimeError("password=hunter2 at /secret/path")

    boom = Boom(project, ws.out_dir, legacy, seeds, max_attempts=1)
    result = asyncio.run(make_handler(boom, "list_models")({}))
    assert result["is_error"]
    assert "hunter2" not in result["content"][0]["text"]
    assert "RuntimeError" in result["content"][0]["text"]


def test_progress_events_for_humans(tmp_path: Path, project, legacy, seeds) -> None:
    events: list[str] = []
    out = tmp_path / "out"
    scaffold(out, project.input_tables)
    ws = Workspace(project, out, legacy, seeds, max_attempts=3, on_event=events.append)
    ws.begin(PROC03)
    files = reference_files("order_size_bands")
    rel = "marts/order_size_bands.sql"
    for path, sql in files.items():
        ws.write_model(path, sql)
    ws.write_model(rel, files[rel].replace("substr('unknown', 1, 6)", "'unknown'"))
    ws.run_verification()
    ws.write_model(rel, files[rel])
    ws.run_verification()
    assert f"wrote {rel}" in events
    attempts = [e for e in events if e.startswith("verification attempt")]
    assert attempts[0].startswith("verification attempt 1: MISMATCH (data diff, first failing")
    assert attempts[0].endswith(("row differs)", "rows differ)"))
    assert attempts[1] == f"verification attempt 2: VERIFIED on {len(seeds)}/{len(seeds)} seed sets"
