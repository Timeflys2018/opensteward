from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from pyclaw.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from pyclaw.core.agent.tools.request_handoff import RequestHandoffTool


def _ctx(tmp_path: Path, *, subagent_depth: int = 0) -> ToolContext:
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras={},
        subagent_depth=subagent_depth,
    )


def _registry_with_handoff() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(RequestHandoffTool())
    return registry


def _request_handoff_call(call_id: str = "1", **args: Any) -> dict[str, Any]:
    import json

    payload = {
        "target": args.get("target", "reviewer"),
        "task": args.get("task", "review the diff for security"),
    }
    if "context_hint" in args:
        payload["context_hint"] = args["context_hint"]
    return {
        "id": call_id,
        "function": {
            "name": "request_handoff",
            "arguments": json.dumps(payload),
        },
    }


class TestParentAgentBlock:
    @pytest.mark.asyncio
    async def test_parent_invocation_returns_block_error(
        self, tmp_path: Path
    ) -> None:
        registry = _registry_with_handoff()
        ctx = _ctx(tmp_path, subagent_depth=0)
        results = await execute_tool_calls(
            registry, [_request_handoff_call()], ctx
        )
        assert len(results) == 1
        assert results[0].is_error
        text = results[0].content[0].text
        assert "sub-agent-only" in text
        assert "sub_agent" in text

    @pytest.mark.asyncio
    async def test_subagent_invocation_not_blocked(self, tmp_path: Path) -> None:
        registry = _registry_with_handoff()
        ctx = _ctx(tmp_path, subagent_depth=1)
        results = await execute_tool_calls(
            registry, [_request_handoff_call()], ctx
        )
        assert len(results) == 1
        text = results[0].content[0].text
        assert "sub-agent-only" not in text

    @pytest.mark.asyncio
    async def test_block_message_distinct_from_blocked_parent_only(
        self, tmp_path: Path
    ) -> None:
        registry = _registry_with_handoff()
        ctx = _ctx(tmp_path, subagent_depth=0)
        results = await execute_tool_calls(
            registry, [_request_handoff_call()], ctx
        )
        text = results[0].content[0].text
        assert "parent-agent-only" not in text
        assert "raw results" not in text


class TestParentBlockMixedBatch:
    @pytest.mark.asyncio
    async def test_parent_request_handoff_blocked_other_tools_proceed(
        self, tmp_path: Path
    ) -> None:
        from pyclaw.models import TextBlock, ToolResult

        class _EchoTool:
            name = "echo"
            description = "echo"
            parameters = {"type": "object", "properties": {}}
            side_effect = False
            tool_class = "read"

            async def execute(
                self, args: dict[str, Any], context: ToolContext
            ) -> ToolResult:
                return ToolResult(
                    tool_call_id=args.get("_call_id", ""),
                    content=[TextBlock(text="echoed")],
                )

        registry = _registry_with_handoff()
        registry.register(_EchoTool())
        ctx = _ctx(tmp_path, subagent_depth=0)

        echo_call = {
            "id": "2",
            "function": {"name": "echo", "arguments": "{}"},
        }
        results = await execute_tool_calls(
            registry, [_request_handoff_call(call_id="1"), echo_call], ctx
        )
        assert len(results) == 2
        assert results[0].is_error
        assert "sub-agent-only" in results[0].content[0].text
        assert not results[1].is_error
        assert results[1].content[0].text == "echoed"
