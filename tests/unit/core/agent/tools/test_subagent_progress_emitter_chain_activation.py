"""Phase 3.1 unit tests for emitter activation under chain-context dispatch.

Spec: openspec/changes/add-multi-agent-delegate-v15-phase31-chain-ui/specs/multi-agent-delegate/spec.md
ADDED Requirement "Emitter activation extends to chain-context dispatches".

Verifies the widened activation gate predicate:
    accepted_n >= 2 OR has_accepted_chain_dispatch

where has_accepted_chain_dispatch intersects pending_handoff_dispatch_extras
keys with the post-rate-limit accepted call_ids (per Oracle F2 defensive form).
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
from unione.models.agent import SubagentProgressBatch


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
    captured_extras: list[dict] = field(default_factory=list)
    captured_emitters: list[object] = field(default_factory=list)

    async def execute(self, args: dict, context: ToolContext) -> ToolResult:
        self.captured_extras.append(dict(context.extras))
        self.captured_emitters.append(
            context.extras.get("subagent_progress_emitter")
        )
        await asyncio.sleep(0.01)
        return ToolResult(
            tool_call_id="",
            content=[TextBlock(text=f"sub_agent done: {args.get('task')}")],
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


def _call(call_id: str, task: str = "do") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "sub_agent",
            "arguments": (
                '{"agent_name":"reviewer","task":"' + task + '"}'
            ),
        },
    }


@pytest.mark.asyncio
async def test_n1_accepted_chain_dispatch_activates_emitter() -> None:
    """Phase 3.1: N=1 dispatch in chain context activates emitter."""
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    captured: list[SubagentProgressBatch] = []
    ctx = _ctx(
        captured,
        pending_handoff_dispatch_extras={
            "c1": {
                "handoff_chain_id": "chain_abc",
                "handoff_hop_index": 1,
                "effective_hop_index": 1,
                "pending_handoff_source_subagent": "coder",
            }
        },
    )

    await execute_tool_calls(registry, [_call("c1", "review")], ctx)

    assert len(sub_tool.captured_emitters) == 1
    emitter = sub_tool.captured_emitters[0]
    assert emitter is not None, "chain N=1 dispatch must activate emitter"
    assert isinstance(emitter, SubagentProgressEmitter)
    extras = sub_tool.captured_extras[0]
    assert "progress_batch_id" in extras
    assert isinstance(extras["progress_batch_id"], str)


@pytest.mark.asyncio
async def test_n1_non_chain_does_not_activate_emitter() -> None:
    """V1 byte-identical: N=1 without chain context skips emitter."""
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    captured: list[SubagentProgressBatch] = []
    ctx = _ctx(captured)

    await execute_tool_calls(registry, [_call("c1")], ctx)

    assert len(sub_tool.captured_emitters) == 1
    assert sub_tool.captured_emitters[0] is None
    extras = sub_tool.captured_extras[0]
    assert "progress_batch_id" not in extras
    assert "subagent_progress_emitter" not in extras


@pytest.mark.asyncio
async def test_n1_chain_in_dict_but_not_accepted_does_not_activate() -> None:
    """Defensive predicate: dispatch_extras has entries but for unrelated call_ids.

    Currently unreachable under runner.py code (cap-exceeded calls are stripped
    before pending_handoff_dispatch_extras is computed) but the activation gate
    must guard against future runner restructuring (Phase 3.2).
    """
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    captured: list[SubagentProgressBatch] = []
    ctx = _ctx(
        captured,
        pending_handoff_dispatch_extras={
            "c_other_call_not_accepted": {
                "handoff_chain_id": "chain_xyz",
                "pending_handoff_source_subagent": "coder",
            }
        },
    )

    await execute_tool_calls(registry, [_call("c1")], ctx)

    assert sub_tool.captured_emitters[0] is None, (
        "non-empty dispatch_extras for non-accepted call_id must NOT activate "
        "emitter (defensive intersect predicate)"
    )


@pytest.mark.asyncio
async def test_mixed_batch_chain_and_fanout_shares_emitter() -> None:
    """Mixed batch: 1 chain N=1 + 1 fan-out fresh shares one emitter.

    Both calls share the same progress_batch_id. Per-call extras differ:
    only the chain dispatch has handoff_chain_id propagated.
    """
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    captured: list[SubagentProgressBatch] = []
    ctx = _ctx(
        captured,
        pending_handoff_dispatch_extras={
            "c_chain": {
                "handoff_chain_id": "chain_aaa",
                "handoff_hop_index": 1,
                "effective_hop_index": 1,
                "pending_handoff_source_subagent": "coder",
            }
        },
    )

    await execute_tool_calls(
        registry,
        [_call("c_chain", "review"), _call("c_fresh", "explore")],
        ctx,
    )

    assert len(sub_tool.captured_emitters) == 2
    e1, e2 = sub_tool.captured_emitters
    assert e1 is not None and e2 is not None
    assert e1 is e2, "mixed batch siblings must share emitter"

    extras_chain, extras_fresh = sub_tool.captured_extras
    assert extras_chain.get("progress_batch_id") == extras_fresh.get(
        "progress_batch_id"
    )
    assert extras_chain.get("handoff_chain_id") == "chain_aaa"
    assert "handoff_chain_id" not in extras_fresh


@pytest.mark.asyncio
async def test_two_chain_dispatches_in_same_batch_share_emitter() -> None:
    """Adversarial C3 edge: two different chains' targets in same turn.

    Both activate emitter, both items get chain context populated,
    but with different handoff_chain_id values.
    """
    registry = ToolRegistry()
    sub_tool = _StubSubAgentTool()
    registry.register(sub_tool)

    captured: list[SubagentProgressBatch] = []
    ctx = _ctx(
        captured,
        pending_handoff_dispatch_extras={
            "c_a": {
                "handoff_chain_id": "chain_aaa",
                "handoff_hop_index": 1,
                "effective_hop_index": 1,
                "pending_handoff_source_subagent": "coder",
            },
            "c_b": {
                "handoff_chain_id": "chain_bbb",
                "handoff_hop_index": 1,
                "effective_hop_index": 1,
                "pending_handoff_source_subagent": "explorer",
            },
        },
    )

    await execute_tool_calls(
        registry,
        [_call("c_a", "review_a"), _call("c_b", "review_b")],
        ctx,
    )

    assert len(sub_tool.captured_emitters) == 2
    e1, e2 = sub_tool.captured_emitters
    assert e1 is e2, "two chain dispatches in same batch must share emitter"

    extras_a, extras_b = sub_tool.captured_extras
    assert extras_a.get("handoff_chain_id") == "chain_aaa"
    assert extras_b.get("handoff_chain_id") == "chain_bbb"
    assert extras_a.get("progress_batch_id") == extras_b.get("progress_batch_id")
