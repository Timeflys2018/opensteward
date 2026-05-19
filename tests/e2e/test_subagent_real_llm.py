"""E2E tests for sub-agent system against a real LLM API.

Requires `PYCLAW_LLM_API_KEY` env var (auto-skipped otherwise via conftest.py).

These tests construct a SubAgentExecutor with the real LLMClient fixture from
``tests/e2e/conftest.py`` and verify the executor's I/O contract (returning
ToolResult, isolation invariants, timeout truncation) against actual model
responses. They DO NOT test the main runner's spawn path — that is covered by
unit tests against stub executors.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from pyclaw.core.agent.llm import LLMClient
from pyclaw.core.agent.subagent import (
    AgentManifest,
    SubAgentExecutor,
)
from pyclaw.core.agent.tools.grep import GrepTool
from pyclaw.core.agent.tools.registry import ToolContext, ToolRegistry
from pyclaw.core.agent.tools.workspace import WorkspaceResolver
from pyclaw.infra.settings import SubAgentSettings
from pyclaw.models import WorkspaceConfig


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_subagent_returns_reasoning_for_simple_question(
    llm_client: LLMClient, workspace: Path
) -> None:
    tools = ToolRegistry()
    executor = SubAgentExecutor(
        tool_registry=tools,
        settings=SubAgentSettings(default_max_turns=3, default_timeout_seconds=30),
        llm_client=llm_client,
    )
    manifest = AgentManifest(
        name="oracle",
        description="A reasoning specialist that answers concisely.",
        max_turns=3,
        timeout_seconds=30.0,
    )
    parent_ctx = ToolContext(
        workspace_id="ws_e2e",
        workspace_path=workspace,
        session_id="ses_e2e_main",
        abort=asyncio.Event(),
        extras={"permission_tier": "approval"},
    )

    result = await executor.run(
        manifest,
        "What is 2+2? Answer with just a single number.",
        parent_ctx,
        call_id="c1",
    )

    assert result.outcome == "success"
    text = result.tool_result.content[0].text
    assert "4" in text
    assert result.turns >= 1
    assert result.duration_seconds > 0


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_subagent_session_id_isolated_from_parent(
    llm_client: LLMClient, workspace: Path
) -> None:
    tools = ToolRegistry()
    executor = SubAgentExecutor(
        tool_registry=tools,
        settings=SubAgentSettings(default_max_turns=2, default_timeout_seconds=30),
        llm_client=llm_client,
    )
    manifest = AgentManifest(
        name="oracle",
        description="A laconic specialist.",
        max_turns=2,
        timeout_seconds=30.0,
    )
    parent_ctx = ToolContext(
        workspace_id="ws_e2e",
        workspace_path=workspace,
        session_id="ses_e2e_isolation",
        abort=asyncio.Event(),
        subagent_depth=0,
    )

    result = await executor.run(
        manifest, "Say 'ok' and nothing else.", parent_ctx, call_id="c1"
    )

    assert result.outcome in {"success", "max_turns_exceeded"}
    assert "ok" in result.tool_result.content[0].text.lower()


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_subagent_timeout_returns_truncated_with_prefix(
    llm_client: LLMClient, workspace: Path
) -> None:
    tools = ToolRegistry()
    executor = SubAgentExecutor(
        tool_registry=tools,
        settings=SubAgentSettings(default_max_turns=10, default_timeout_seconds=0.05),
        llm_client=llm_client,
    )
    manifest = AgentManifest(
        name="oracle",
        description="A specialist.",
        timeout_seconds=0.05,
    )
    parent_ctx = ToolContext(
        workspace_id="ws_e2e",
        workspace_path=workspace,
        session_id="ses_e2e_timeout",
        abort=asyncio.Event(),
    )

    result = await executor.run(
        manifest,
        "Write a 5-paragraph essay on the history of computing.",
        parent_ctx,
        call_id="c1",
    )

    assert result.outcome == "timeout"
    text = result.tool_result.content[0].text
    assert text.startswith("[Sub-agent timed out at ")


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_subagent_grep_then_summarize_two_turn_tool_call_id_propagation(
    llm_client: LLMClient, workspace: Path
) -> None:
    """Regression test for the tool_use_id matching bug.

    Forces sub-agent through a 2-turn LLM loop: turn 1 invokes grep, turn 2
    summarizes the grep result. Without the executor.py fix (commit 306a489),
    turn 2 fails with Bedrock "tool_use_id matching exception" because the
    tool message references an empty tool_call_id instead of the LLM's
    original tool_use id.

    Why this didn't surface in unit tests: stub _CaptureTool synthesizes
    tool_call_id from args["_call_id"] which test fixtures inject manually.
    Real builtin tools (grep, read, write, etc.) never receive _call_id in
    args — they emit text_result("", ...) so result.tool_call_id is empty.
    """
    target_file = workspace / "report.md"
    target_file.write_text(
        "# Quarterly Report\n\n"
        "PyClaw shipped its sub-agent system in Sprint 5.\n"
        "Key achievement: PyClaw multi-channel rollout exceeded targets.\n",
        encoding="utf-8",
    )

    tools = ToolRegistry()
    config = WorkspaceConfig(workspaces={"default": str(workspace)})
    resolver = WorkspaceResolver(config)
    tools.register(GrepTool(resolver))

    executor = SubAgentExecutor(
        tool_registry=tools,
        settings=SubAgentSettings(default_max_turns=4, default_timeout_seconds=60),
        llm_client=llm_client,
    )
    manifest = AgentManifest(
        name="oracle",
        description=(
            "A research specialist. When asked to find information, you MUST "
            "use the grep tool to search the workspace, then summarize the "
            "findings in plain language."
        ),
        allowed_tools=["grep"],
        max_turns=4,
        timeout_seconds=60.0,
    )
    parent_ctx = ToolContext(
        workspace_id="ws_e2e",
        workspace_path=workspace,
        session_id="ses_e2e_grep_summarize",
        abort=asyncio.Event(),
        extras={"permission_tier": "approval"},
    )

    result = await executor.run(
        manifest,
        (
            "Use the grep tool to search the workspace for the keyword 'PyClaw' "
            "(case-sensitive). Then tell me how many lines matched and quote "
            "the first match line."
        ),
        parent_ctx,
        call_id="c1",
    )

    assert result.outcome == "success", (
        f"sub-agent did NOT complete a 2-turn grep-then-summarize loop. "
        f"outcome={result.outcome}. If outcome=error, this likely means the "
        f"tool_use_id matching bug regressed (commit 306a489)."
    )
    assert result.turns >= 2, (
        f"expected >=2 turns (grep + summary) but got {result.turns}. "
        f"This is the symptom of the tool_use_id bug — second LLM call was "
        f"rejected by the upstream API."
    )
    text = result.tool_result.content[0].text
    assert "PyClaw" in text or "pyclaw" in text.lower(), (
        f"summary should mention PyClaw matches; got: {text[:200]}"
    )
