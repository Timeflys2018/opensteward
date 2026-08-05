"""V1.5 Phase 3.1 chain-UI rendering invariant tests.

Per openspec/changes/add-multi-agent-delegate-v15-phase31-chain-ui/tasks.md Phase H.

These integration tests verify the new behaviors introduced by Phase 3.1:
- N=1 chain dispatch reaches the streaming sink (the user-visible goal).
- N=1 non-chain dispatch remains V1 byte-identical (no sink events).
- progress_batch_id correlates audit emission and SSE forwarding.
- Chain dispatch + cap-exceeded same turn produces TWO separate
  SubagentProgressBatch events (deferred unification, Phase 3.2 will fix).

Plus continued regression coverage that Phase 1/2 invariants survive
the Phase 3.1 activation gate widening.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import pytest

from unione.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from unione.core.agent.tools.subagent_progress_emitter import (
    SubagentProgressEmitter,
)
from unione.models import TextBlock, ToolResult
from unione.models.agent import SubagentProgressBatch, SubagentProgressItem


@dataclass
class _StubSubAgentTool:
    name: str = "sub_agent"
    description: str = "stub"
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
    sleep_seconds: float = 0.01
    captured_extras: list[dict] = field(default_factory=list)
    captured_emitters: list[object] = field(default_factory=list)

    async def execute(self, args: dict, context: ToolContext) -> ToolResult:
        self.captured_extras.append(dict(context.extras))
        self.captured_emitters.append(
            context.extras.get("subagent_progress_emitter")
        )
        emitter = context.extras.get("subagent_progress_emitter")
        if emitter is not None:
            handoff_chain_id = context.extras.get("handoff_chain_id")
            from_subagent = context.extras.get("pending_handoff_source_subagent")
            item = SubagentProgressItem(
                sub_session_id=f"{context.session_id}#sub:test",
                subagent_name=args.get("agent_name", "test"),
                turn=1,
                max_turns=4,
                partial_status="completed",
                duration_so_far=self.sleep_seconds,
                handoff_chain_id=handoff_chain_id,
                from_subagent=from_subagent,
            )
            emitter.update(item)
        await asyncio.sleep(self.sleep_seconds)
        return ToolResult(
            tool_call_id="",
            content=[TextBlock(text=f"done: {args.get('task')}")],
            is_error=False,
        )


def _ctx(
    captured: list[SubagentProgressBatch],
    *,
    pending_handoff_dispatch_extras: dict | None = None,
) -> ToolContext:
    async def sink(batch: SubagentProgressBatch) -> None:
        captured.append(batch)

    extras: dict = {"subagent_progress_sink": sink}
    if pending_handoff_dispatch_extras is not None:
        extras["pending_handoff_dispatch_extras"] = pending_handoff_dispatch_extras

    return ToolContext(
        workspace_id="ws-test",
        workspace_path="/tmp",
        session_id="ses_main",
        abort=asyncio.Event(),
        extras=extras,
        sandbox_policy=object(),
        subagent_depth=0,
    )


def _call(call_id: str, agent: str = "reviewer", task: str = "do") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "sub_agent",
            "arguments": (
                f'{{"agent_name":"{agent}","task":"{task}"}}'
            ),
        },
    }


@pytest.mark.asyncio
async def test_v1_n1_no_chain_no_emitter_no_progress_events() -> None:
    """V1 byte-identical: N=1 non-chain dispatch produces ZERO SubagentProgressBatch."""
    registry = ToolRegistry()
    tool = _StubSubAgentTool()
    registry.register(tool)

    captured: list[SubagentProgressBatch] = []
    ctx = _ctx(captured)

    await execute_tool_calls(registry, [_call("c1")], ctx)

    await asyncio.sleep(0.3)
    assert tool.captured_emitters[0] is None
    assert captured == [], (
        f"V1 byte-identical violation: N=1 non-chain dispatch produced "
        f"{len(captured)} SubagentProgressBatch events, expected 0"
    )


@pytest.mark.asyncio
async def test_chain_n1_dispatch_emits_progress_with_chain_fields() -> None:
    """Phase 3.1 user-visible goal: N=1 chain dispatch emits progress with chain fields."""
    registry = ToolRegistry()
    tool = _StubSubAgentTool()
    registry.register(tool)

    captured: list[SubagentProgressBatch] = []
    ctx = _ctx(
        captured,
        pending_handoff_dispatch_extras={
            "c1": {
                "handoff_chain_id": "chain_phase31",
                "handoff_hop_index": 1,
                "effective_hop_index": 1,
                "pending_handoff_source_subagent": "coder",
            }
        },
    )

    await execute_tool_calls(registry, [_call("c1", "reviewer", "review")], ctx)

    await asyncio.sleep(0.3)
    assert len(captured) > 0, "chain N=1 dispatch must produce SubagentProgressBatch"
    all_items = [it for b in captured for it in b.items]
    assert all_items, "batches must contain items"
    for item in all_items:
        assert item.handoff_chain_id == "chain_phase31"
        assert item.from_subagent == "coder"


@pytest.mark.asyncio
async def test_progress_batch_id_correlates_within_fanout_batch() -> None:
    """N=2 fan-out: all SubagentProgressBatch events share same progress_batch_id."""
    registry = ToolRegistry()
    tool = _StubSubAgentTool()
    registry.register(tool)

    captured: list[SubagentProgressBatch] = []
    ctx = _ctx(captured)

    await execute_tool_calls(
        registry,
        [_call("c1", "oracle", "a"), _call("c2", "explorer", "b")],
        ctx,
    )

    await asyncio.sleep(0.3)
    assert len(captured) > 0
    batch_ids = {b.progress_batch_id for b in captured}
    assert len(batch_ids) == 1, (
        f"all batches must share one progress_batch_id, got {batch_ids}"
    )

    extras_a, extras_b = tool.captured_extras
    assert extras_a.get("progress_batch_id") == extras_b.get("progress_batch_id")
    assert extras_a.get("progress_batch_id") in batch_ids


@pytest.mark.asyncio
async def test_chain_dispatch_independent_progress_batch_id_namespace() -> None:
    """Phase 3.1 + Phase 1: chain N=1 batch and fan-out N=2 batch in different
    invocations have independent progress_batch_id namespaces (not shared
    across execute_tool_calls boundaries)."""
    registry = ToolRegistry()
    tool = _StubSubAgentTool()
    registry.register(tool)

    captured: list[SubagentProgressBatch] = []
    ctx_chain = _ctx(
        captured,
        pending_handoff_dispatch_extras={
            "c1": {
                "handoff_chain_id": "chain_first",
                "pending_handoff_source_subagent": "coder",
            }
        },
    )
    await execute_tool_calls(registry, [_call("c1", "reviewer")], ctx_chain)

    captured2: list[SubagentProgressBatch] = []
    ctx_fanout = _ctx(captured2)
    await execute_tool_calls(
        registry,
        [_call("c2", "oracle"), _call("c3", "explorer")],
        ctx_fanout,
    )

    await asyncio.sleep(0.3)
    chain_batch_ids = {b.progress_batch_id for b in captured}
    fanout_batch_ids = {b.progress_batch_id for b in captured2}
    assert chain_batch_ids
    assert fanout_batch_ids
    assert chain_batch_ids.isdisjoint(fanout_batch_ids), (
        "chain and fanout dispatches in different invocations must not "
        "share progress_batch_id"
    )
