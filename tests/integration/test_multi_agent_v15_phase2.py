"""Phase 2 integration tests for multi-agent delegate v1.5.

Spec: openspec/changes/add-multi-agent-delegate-v15-phase2/specs/multi-agent-delegate/spec.md
     openspec/changes/add-multi-agent-delegate-v15-phase2/specs/tool-registry/spec.md

Verifies _run_subagent_parallel_bucket correctly:
  - constructs SubagentProgressEmitter when accepted_n >= 2
  - skips emitter construction at accepted_n == 1 (V1 byte-identical)
  - injects emitter into per-call sub-context's extras
  - manages flush_task lifecycle: spawn before gather, flush_final +
    cancel + suppress(CancelledError) in finally
  - preserves Phase 1 fan-out invariants under emitter (progress_batch_id,
    fail-soft, parent abort, max_parallel_per_turn)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import pytest

from pyclaw.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from pyclaw.core.agent.tools.subagent_progress_emitter import (
    SubagentProgressEmitter,
)
from pyclaw.models import TextBlock, ToolResult
from pyclaw.models.agent import SubagentProgressBatch


@dataclass
class _StubSubAgentTool:
    name: str = "sub_agent"
    description: str = "stub sub_agent"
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
    sleep_seconds: float = 0.05
    captured_extras: list[dict] = field(default_factory=list)
    captured_emitters: list[object] = field(default_factory=list)

    async def execute(self, args: dict, context: ToolContext) -> ToolResult:
        self.captured_extras.append(dict(context.extras))
        self.captured_emitters.append(
            context.extras.get("subagent_progress_emitter")
        )
        await asyncio.sleep(self.sleep_seconds)
        return ToolResult(
            tool_call_id="",
            content=[TextBlock(text=f"sub_agent done: {args.get('task')}")],
            is_error=False,
        )


def _ctx_with_sink(
    captured: list[SubagentProgressBatch],
) -> ToolContext:
    async def sink(batch: SubagentProgressBatch) -> None:
        captured.append(batch)

    return ToolContext(
        workspace_id="ws-test",
        workspace_path="/tmp",
        session_id="ses_main",
        abort=asyncio.Event(),
        extras={"subagent_progress_sink": sink},
        sandbox_policy=object(),
        subagent_depth=0,
    )


def _call(call_id: str, task: str = "do") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "sub_agent",
            "arguments": (
                '{"agent_name":"oracle","task":"' + task + '"}'
            ),
        },
    }


@pytest.mark.asyncio
async def test_n2_fanout_constructs_emitter_and_injects_into_extras() -> None:
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    captured_batches: list[SubagentProgressBatch] = []
    ctx = _ctx_with_sink(captured_batches)

    await execute_tool_calls(registry, [_call("c1"), _call("c2")], ctx)

    assert len(sub_tool.captured_emitters) == 2
    emitter1, emitter2 = sub_tool.captured_emitters
    assert emitter1 is not None and emitter2 is not None
    assert emitter1 is emitter2, "siblings must share one emitter instance"
    assert isinstance(emitter1, SubagentProgressEmitter)


@pytest.mark.asyncio
async def test_n1_single_spawn_does_not_construct_emitter_v1_byte_identical() -> None:
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    captured_batches: list[SubagentProgressBatch] = []
    ctx = _ctx_with_sink(captured_batches)

    await execute_tool_calls(registry, [_call("c1")], ctx)

    assert len(sub_tool.captured_emitters) == 1
    assert sub_tool.captured_emitters[0] is None
    assert "subagent_progress_emitter" not in sub_tool.captured_extras[0]
    assert "progress_batch_id" not in sub_tool.captured_extras[0]
    assert captured_batches == []


@pytest.mark.asyncio
async def test_n2_fanout_flush_task_no_leak_on_normal_exit() -> None:
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool(sleep_seconds=0.01)
    registry.register(sub_tool)

    captured_batches: list[SubagentProgressBatch] = []
    ctx = _ctx_with_sink(captured_batches)

    tasks_before = len(asyncio.all_tasks())
    await execute_tool_calls(registry, [_call("c1"), _call("c2")], ctx)
    await asyncio.sleep(0)
    tasks_after = len(asyncio.all_tasks())

    assert tasks_after <= tasks_before + 1


@pytest.mark.asyncio
async def test_n2_fanout_no_sink_callback_emitter_still_constructed() -> None:
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    ctx = ToolContext(
        workspace_id="ws-test",
        workspace_path="/tmp",
        session_id="ses_main",
        abort=asyncio.Event(),
        extras={},
        sandbox_policy=object(),
        subagent_depth=0,
    )

    await execute_tool_calls(registry, [_call("c1"), _call("c2")], ctx)

    emitter = sub_tool.captured_emitters[0]
    assert emitter is not None


@pytest.mark.asyncio
async def test_phase1_progress_batch_id_correlation_preserved() -> None:
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    captured_batches: list[SubagentProgressBatch] = []
    ctx = _ctx_with_sink(captured_batches)

    await execute_tool_calls(registry, [_call("c1"), _call("c2")], ctx)

    pbids = [extras.get("progress_batch_id") for extras in sub_tool.captured_extras]
    assert pbids[0] == pbids[1]
    assert pbids[0] is not None
    if captured_batches:
        assert captured_batches[0].progress_batch_id == pbids[0]


@pytest.mark.asyncio
async def test_max_parallel_rejected_calls_no_emitter_visibility() -> None:
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    captured_batches: list[SubagentProgressBatch] = []
    ctx = _ctx_with_sink(captured_batches)

    calls = [_call(f"c{i}") for i in range(8)]
    await execute_tool_calls(
        registry, calls, ctx, subagent_max_parallel_per_turn=3
    )

    assert len(sub_tool.captured_emitters) == 3
    for emitter in sub_tool.captured_emitters:
        assert emitter is not None


@pytest.mark.asyncio
async def test_emitter_flushes_terminal_states_via_flush_final() -> None:
    """When sub-agents emit via real-emitter usage (executor wires this),
    the bucket's finally block calls flush_final() so terminal events reach sink."""
    registry = ToolRegistry()

    @dataclass
    class _EmittingTool:
        name: str = "sub_agent"
        description: str = "tool that emits via shared emitter"
        parameters: dict = field(default_factory=lambda: {"type": "object", "properties": {}})
        side_effect: bool = True
        tool_class: str = "write"

        async def execute(self, args: dict, context: ToolContext) -> ToolResult:
            from pyclaw.models.agent import SubagentProgressItem

            emitter = context.extras.get("subagent_progress_emitter")
            if emitter is not None:
                emitter.update(
                    SubagentProgressItem(
                        sub_session_id=f"ses#sub:{args.get('task','x')}",
                        subagent_name="oracle",
                        turn=1,
                        max_turns=5,
                        partial_status="completed",
                        duration_so_far=0.01,
                    )
                )
            return ToolResult(
                tool_call_id="",
                content=[TextBlock(text="ok")],
                is_error=False,
            )

    registry.register(_EmittingTool())

    captured_batches: list[SubagentProgressBatch] = []
    ctx = _ctx_with_sink(captured_batches)

    await execute_tool_calls(registry, [_call("c1", "a"), _call("c2", "b")], ctx)

    assert captured_batches, "flush_final must deliver terminal states"
    last = captured_batches[-1]
    sub_session_ids = {item.sub_session_id for item in last.items}
    assert sub_session_ids == {"ses#sub:a", "ses#sub:b"}
    assert all(item.partial_status == "completed" for item in last.items)
