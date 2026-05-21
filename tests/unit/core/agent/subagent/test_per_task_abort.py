"""Phase 1 F5: per-task abort fail-soft semantics for the ``subagent_parallel`` bucket.

Per ``openspec/changes/add-multi-agent-delegate-v15-phase1/specs/multi-agent-delegate/spec.md``
ADDED Requirement "Fail-soft batch semantics — failed sub-agent does not cancel siblings".

These tests verify that when N sub_agent tool calls run in parallel:

- A per-task failure (Exception) is wrapped as ``is_error=True ToolResult``
- Siblings continue to completion (do NOT get cancelled)
- Parent abort still cancels ALL siblings (V1 invariant 5 preserved)
- ``isinstance(BaseException)`` check correctly handles ``asyncio.CancelledError``
  (which inherits from ``BaseException`` directly in Python 3.12+)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from pyclaw.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from pyclaw.models import TextBlock, ToolResult


@dataclass
class _BehaviorTool:
    """Stub sub_agent tool whose behavior is configurable per call_id.

    behavior_by_task: maps task string → 'success' / 'value_error' / 'timeout' /
    'long_running' / 'check_abort'. The tool inspects the task arg to decide
    what to do.
    """

    name: str = "sub_agent"
    description: str = "behavioral stub sub_agent"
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
    behavior_by_task: dict[str, str] = field(default_factory=dict)
    completed_tasks: list[str] = field(default_factory=list)

    async def execute(self, args: dict, context: ToolContext) -> ToolResult:
        task = args.get("task", "")
        behavior = self.behavior_by_task.get(task, "success")

        if behavior == "value_error":
            raise ValueError(f"task {task} hit ValueError")
        if behavior == "timeout":
            await asyncio.sleep(0.05)
            raise asyncio.TimeoutError(f"task {task} timed out")
        if behavior == "long_running":
            for _ in range(50):
                await asyncio.sleep(0.04)
                if context.abort.is_set():
                    raise asyncio.CancelledError(f"task {task} aborted")
            self.completed_tasks.append(task)
            return ToolResult(
                tool_call_id="",
                content=[TextBlock(text=f"sub_agent done: {task}")],
                is_error=False,
            )

        await asyncio.sleep(0.01)
        self.completed_tasks.append(task)
        return ToolResult(
            tool_call_id="",
            content=[TextBlock(text=f"sub_agent done: {task}")],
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


def _build_call(task: str, call_id: str) -> dict:
    import json

    return {
        "id": call_id,
        "function": {
            "name": "sub_agent",
            "arguments": json.dumps({"agent_name": "oracle", "task": task}),
        },
    }


@pytest.mark.asyncio
async def test_one_task_failure_does_not_cancel_siblings(tmp_path: Path) -> None:
    """When 3 sub_agents run in parallel and the middle one raises ValueError, the other 2 MUST complete normally."""
    registry = ToolRegistry()
    tool = _BehaviorTool(behavior_by_task={"middle": "value_error"})
    registry.register(tool)

    calls = [
        _build_call("alpha", "c1"),
        _build_call("middle", "c2"),
        _build_call("beta", "c3"),
    ]

    results = await execute_tool_calls(registry, calls, _ctx(tmp_path))

    assert len(results) == 3
    assert not results[0].is_error
    assert "alpha" in results[0].content[0].text
    assert results[1].is_error
    assert "[Sub-agent failed: ValueError]" in results[1].content[0].text
    assert "middle hit ValueError" in results[1].content[0].text
    assert not results[2].is_error
    assert "beta" in results[2].content[0].text
    assert set(tool.completed_tasks) == {"alpha", "beta"}


@pytest.mark.asyncio
async def test_one_task_timeout_does_not_cancel_siblings(tmp_path: Path) -> None:
    """When the middle sub_agent raises asyncio.TimeoutError, the other 2 MUST complete normally."""
    registry = ToolRegistry()
    tool = _BehaviorTool(behavior_by_task={"middle": "timeout"})
    registry.register(tool)

    calls = [
        _build_call("alpha", "c1"),
        _build_call("middle", "c2"),
        _build_call("beta", "c3"),
    ]

    results = await execute_tool_calls(registry, calls, _ctx(tmp_path))

    assert len(results) == 3
    assert not results[0].is_error
    assert results[1].is_error
    assert "[Sub-agent failed: TimeoutError]" in results[1].content[0].text
    assert not results[2].is_error
    assert set(tool.completed_tasks) == {"alpha", "beta"}


@pytest.mark.asyncio
async def test_parent_abort_cancels_all_tasks(tmp_path: Path) -> None:
    """When parent_ctx.abort is set mid-batch, all 3 long-running sub_agents MUST exit and return aborted ToolResults."""
    registry = ToolRegistry()
    tool = _BehaviorTool(
        behavior_by_task={"a": "long_running", "b": "long_running", "c": "long_running"}
    )
    registry.register(tool)

    ctx = _ctx(tmp_path)

    calls = [
        _build_call("a", "c1"),
        _build_call("b", "c2"),
        _build_call("c", "c3"),
    ]

    async def trigger_abort() -> None:
        await asyncio.sleep(0.1)
        ctx.abort.set()

    results, _ = await asyncio.gather(
        execute_tool_calls(registry, calls, ctx),
        trigger_abort(),
    )

    assert len(results) == 3
    for i, result in enumerate(results):
        assert result.is_error, f"call #{i} should be aborted (is_error=True)"
        assert "[Sub-agent aborted by parent]" in result.content[0].text, (
            f"call #{i} should have abort prefix, got {result.content[0].text!r}"
        )
    assert tool.completed_tasks == [], (
        "no sub_agent should complete normally when parent aborts mid-batch"
    )


@pytest.mark.asyncio
async def test_failed_task_returns_is_error_tool_result(tmp_path: Path) -> None:
    """When a sub_agent raises ValueError, the wrapped ToolResult MUST have is_error=True, tool_call_id matching original, and the formatted error text."""
    registry = ToolRegistry()
    tool = _BehaviorTool(behavior_by_task={"fail-me": "value_error"})
    registry.register(tool)

    calls = [_build_call("fail-me", "call-xyz-123")]
    results = await execute_tool_calls(registry, calls, _ctx(tmp_path))

    assert len(results) == 1
    failed = results[0]
    assert failed.is_error is True
    assert failed.tool_call_id == "call-xyz-123"
    assert failed.content[0].text.startswith("[Sub-agent failed: ValueError]")
    assert "fail-me hit ValueError" in failed.content[0].text


@pytest.mark.asyncio
async def test_all_failed_returns_n_error_results(tmp_path: Path) -> None:
    """When all 3 sub_agents fail, the batch MUST return 3 is_error=True ToolResults at original indices, with NO exception bubbling to the caller."""
    registry = ToolRegistry()
    tool = _BehaviorTool(
        behavior_by_task={"a": "value_error", "b": "value_error", "c": "value_error"}
    )
    registry.register(tool)

    calls = [
        _build_call("a", "c1"),
        _build_call("b", "c2"),
        _build_call("c", "c3"),
    ]

    results = await execute_tool_calls(registry, calls, _ctx(tmp_path))

    assert len(results) == 3
    for i, (call_id, task) in enumerate([("c1", "a"), ("c2", "b"), ("c3", "c")]):
        assert results[i].is_error
        assert results[i].tool_call_id == call_id
        assert f"task {task} hit ValueError" in results[i].content[0].text
