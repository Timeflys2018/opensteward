"""Phase 1 integration tests for multi-agent delegate v1.5.

Per ``openspec/changes/add-multi-agent-delegate-v15-phase1/specs/multi-agent-delegate/spec.md``
ADDED Requirement "execute_tool_calls routes parallel sub_agent tool calls
to a dedicated subagent_parallel bucket".

These tests verify the runtime-level fan-out behavior at the
``execute_tool_calls`` boundary (the natural seam where sub-agents become
parallel). They use a stub Tool that mimics ``SubAgentTool``'s name + side_effect
contract without wiring a real LLM client.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from pyclaw.core.agent.tools.registry import (
    Tool,
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from pyclaw.models import TextBlock, ToolResult


@dataclass
class _StubSubAgentTool:
    """Mimics SubAgentTool: name='sub_agent', side_effect=True, async execute that sleeps."""

    name: str = "sub_agent"
    description: str = "stub sub_agent tool"
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "agent_name": {"type": "string"},
                "task": {"type": "string"},
            },
            "required": ["agent_name", "task"],
        }
    )
    side_effect: bool = True
    tool_class: str = "write"
    sleep_seconds: float = 1.0
    captured_extras: list[dict] = field(default_factory=list)
    captured_tasks: list[str] = field(default_factory=list)

    async def execute(self, args: dict, context: ToolContext) -> ToolResult:
        self.captured_extras.append(dict(context.extras))
        task = args.get("task", "")
        self.captured_tasks.append(task)
        await asyncio.sleep(self.sleep_seconds)
        return ToolResult(
            tool_call_id="",
            content=[TextBlock(text=f"sub_agent done: {task}")],
            is_error=False,
        )


@dataclass
class _StubReadTool:
    name: str = "read"
    description: str = "stub read tool"
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        }
    )
    side_effect: bool = False
    tool_class: str = "read"

    async def execute(self, args: dict, context: ToolContext) -> ToolResult:
        return ToolResult(
            tool_call_id="",
            content=[TextBlock(text=f"read: {args.get('path', '')}")],
            is_error=False,
        )


@dataclass
class _StubBashTool:
    name: str = "bash"
    description: str = "stub bash tool"
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {"cmd": {"type": "string"}},
            "required": ["cmd"],
        }
    )
    side_effect: bool = True
    tool_class: str = "write"

    async def execute(self, args: dict, context: ToolContext) -> ToolResult:
        return ToolResult(
            tool_call_id="",
            content=[TextBlock(text=f"bash: {args.get('cmd', '')}")],
            is_error=False,
        )


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras={"permission_tier": "yolo"},
    )


def _build_call(name: str, args: dict, call_id: str) -> dict:
    import json

    return {
        "id": call_id,
        "function": {"name": name, "arguments": json.dumps(args)},
    }


@pytest.mark.asyncio
async def test_n_subagent_calls_run_concurrently(tmp_path: Path) -> None:
    """When the LLM emits 2 sub_agent tool calls each sleeping 1s, wall-clock MUST be < 1.5s (concurrent), not ~2s (serial)."""
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool(sleep_seconds=1.0)
    registry.register(sub_tool)

    calls = [
        _build_call("sub_agent", {"agent_name": "oracle", "task": "alpha"}, "c1"),
        _build_call("sub_agent", {"agent_name": "oracle", "task": "beta"}, "c2"),
    ]

    start = time.monotonic()
    results = await execute_tool_calls(registry, calls, _ctx(tmp_path))
    elapsed = time.monotonic() - start

    assert len(results) == 2
    assert all(not r.is_error for r in results)
    assert elapsed < 1.5, (
        f"2 sub_agent calls each sleeping 1s should run concurrently "
        f"(wall-clock < 1.5s), got {elapsed:.2f}s — bucket appears to be serial"
    )


@pytest.mark.asyncio
async def test_single_subagent_call_v1_byte_identical(tmp_path: Path) -> None:
    """When N=1, the resulting ToolContext.extras for the call MUST NOT contain parallel_batch_id (V1 byte-compat)."""
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool(sleep_seconds=0.0)
    registry.register(sub_tool)

    calls = [
        _build_call("sub_agent", {"agent_name": "oracle", "task": "solo"}, "c1"),
    ]

    results = await execute_tool_calls(registry, calls, _ctx(tmp_path))

    assert len(results) == 1
    assert not results[0].is_error
    assert len(sub_tool.captured_extras) == 1
    assert "parallel_batch_id" not in sub_tool.captured_extras[0], (
        "single sub_agent call MUST NOT receive parallel_batch_id "
        "(V1 audit byte-compat — field absent when N=1)"
    )


@pytest.mark.asyncio
async def test_mixed_turn_read_write_subagent(tmp_path: Path) -> None:
    """When the LLM emits 1 read + 1 bash + 2 sub_agents, results MUST preserve original index order, sub_agents MUST run concurrently."""
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool(sleep_seconds=0.5)
    registry.register(sub_tool)
    registry.register(_StubReadTool())
    registry.register(_StubBashTool())

    calls = [
        _build_call("read", {"path": "/tmp/a"}, "c-read"),
        _build_call("sub_agent", {"agent_name": "oracle", "task": "task1"}, "c-sub1"),
        _build_call("bash", {"cmd": "echo hi"}, "c-bash"),
        _build_call("sub_agent", {"agent_name": "oracle", "task": "task2"}, "c-sub2"),
    ]

    start = time.monotonic()
    results = await execute_tool_calls(registry, calls, _ctx(tmp_path))
    elapsed = time.monotonic() - start

    assert len(results) == 4
    assert "read:" in results[0].content[0].text
    assert "sub_agent done: task1" in results[1].content[0].text
    assert "bash:" in results[2].content[0].text
    assert "sub_agent done: task2" in results[3].content[0].text
    assert all(not r.is_error for r in results)
    assert elapsed < 1.0, (
        f"2 sub_agent calls each sleeping 0.5s should run concurrently "
        f"(wall-clock < 1.0s), got {elapsed:.2f}s"
    )

    assert len(sub_tool.captured_extras) == 2
    batch_ids = [extras.get("parallel_batch_id") for extras in sub_tool.captured_extras]
    assert all(b is not None for b in batch_ids), (
        "fan-out batch (N=2 sub_agents) MUST receive parallel_batch_id"
    )
    assert batch_ids[0] == batch_ids[1], (
        "all sub_agents in same batch MUST share the SAME parallel_batch_id"
    )


@pytest.mark.asyncio
async def test_max_parallel_subagents_caps_fanout(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """When LLM emits 8 sub_agent calls and limit is 5, first 5 MUST run, last 3 MUST return rate-limit error, audit MUST emit subagent_fanout_rate_limited."""
    import logging

    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool(sleep_seconds=0.01)
    registry.register(sub_tool)

    calls = [
        _build_call("sub_agent", {"agent_name": "oracle", "task": f"t{i}"}, f"c{i}")
        for i in range(8)
    ]

    with caplog.at_level(logging.INFO, logger="pyclaw.audit.subagent"):
        results = await execute_tool_calls(
            registry, calls, _ctx(tmp_path), subagent_max_parallel_per_turn=5
        )

    assert len(results) == 8
    for i in range(5):
        assert not results[i].is_error, (
            f"call #{i} (within limit) should succeed, got is_error=True: {results[i].content[0].text!r}"
        )
    for i in range(5, 8):
        assert results[i].is_error, f"call #{i} (overflow) should be rate-limited"
        assert "rate-limited" in results[i].content[0].text.lower()
        assert "5 per turn" in results[i].content[0].text

    assert len(sub_tool.captured_tasks) == 5
    assert sub_tool.captured_tasks == ["t0", "t1", "t2", "t3", "t4"]

    rate_limit_records = [
        r for r in caplog.records
        if r.name == "pyclaw.audit.subagent"
        and "subagent_fanout_rate_limited" in r.getMessage()
    ]
    assert len(rate_limit_records) == 1, (
        "exactly 1 subagent_fanout_rate_limited audit event MUST be emitted"
    )
    import json as _json

    payload = _json.loads(rate_limit_records[0].getMessage())
    assert payload["event"] == "subagent_fanout_rate_limited"
    assert payload["requested_n"] == 8
    assert payload["accepted_n"] == 5
    assert payload["rejected_n"] == 3
    assert "parallel_batch_id" in payload
