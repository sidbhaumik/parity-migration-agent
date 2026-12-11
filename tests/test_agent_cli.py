"""Start the real Claude Code CLI with the agent's options and check what the model would see.

No prompt is sent, so nothing is billed. Skipped when the CLI cannot start (not logged in)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from parity.agent import build_options
from parity.tools.server import TOOL_SPECS, build_server
from parity.tools.workspace import Workspace
from parity.verify import load_legacy_project
from tests.fixture_expected import LEGACY_DIR

pytestmark = pytest.mark.sdk


async def _context(tmp_path: Path) -> dict:
    from claude_agent_sdk import ClaudeSDKClient

    ws = Workspace(load_legacy_project(LEGACY_DIR), tmp_path, {}, [object()], max_attempts=1)  # type: ignore[list-item]
    async with ClaudeSDKClient(options=build_options(build_server(ws), cwd=tmp_path)) as c:
        for _ in range(20):  # the in-process server connects shortly after start
            status = await c.get_mcp_status()
            if any(s.get("status") == "connected" for s in status.get("mcpServers", [])):
                break
            await asyncio.sleep(0.5)
        return {"status": status, "context": await c.get_context_usage()}


def test_session_sees_only_parity_tools(tmp_path: Path) -> None:
    try:
        got = asyncio.run(asyncio.wait_for(_context(tmp_path), timeout=90))
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Claude Code CLI unavailable: {type(exc).__name__}")
    servers = got["status"]["mcpServers"]
    assert [s["name"] for s in servers] == ["parity"]  # no user or claude.ai connectors
    ctx = got["context"]
    categories = {c["name"] for c in ctx["categories"]}
    assert "System tools" not in categories  # no built-in tools
    assert sorted(t["name"] for t in ctx["mcpTools"]) == sorted(
        f"mcp__parity__{n}" for n in TOOL_SPECS
    )
    assert ctx["memoryFiles"] == [] and ctx["agents"] == []  # no CLAUDE.md, no subagents
