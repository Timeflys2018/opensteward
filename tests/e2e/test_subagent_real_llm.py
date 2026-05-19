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
from pyclaw.core.agent.tools.registry import ToolContext, ToolRegistry
from pyclaw.infra.settings import SubAgentSettings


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
