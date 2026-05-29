"""Phase 3.1 D: verify chain context fields thread into SubagentProgressItem.

Spec: openspec/changes/add-multi-agent-delegate-v15-phase31-chain-ui/specs/multi-agent-delegate/spec.md
ADDED Requirement "SubagentProgressItem chain-context fields populated".

The threading code (executor.py:487-502) was implemented in Phase 3 but
unreachable for N=1 chain dispatch because the emitter never activated.
Phase 3.1's activation gate widening (Phase C) makes it reachable; these
tests verify the threading actually works under the new activation path.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from pyclaw.core.agent.subagent import AgentManifest
from pyclaw.core.agent.tools.registry import ToolContext
from pyclaw.models.agent import SubagentProgressItem

from .test_executor import (
    _CaptureTool,
    _ScriptedLLM,
    _StubLLMResponse,
    _build_executor,
    _ctx,
    _llm_tool_call,
)
from pyclaw.core.agent.tools.registry import ToolRegistry


class _RecordingEmitter:
    def __init__(self) -> None:
        self.calls: list[SubagentProgressItem] = []

    def update(self, item: SubagentProgressItem) -> None:
        self.calls.append(item)


@pytest.fixture
def manifest() -> AgentManifest:
    return AgentManifest(
        name="reviewer",
        description="test reviewer",
        max_turns=4,
        timeout_seconds=10,
        system_prompt="You are reviewer.",
        omit_memory_context=True,
    )


@pytest.mark.asyncio
async def test_chain_dispatch_progress_item_has_chain_fields_after_phase31_activation(
    tmp_path: Path, manifest: AgentManifest
) -> None:
    tools = ToolRegistry()
    tool = _CaptureTool("grep")
    tools.register(tool)

    llm = _ScriptedLLM(
        responses=[
            _StubLLMResponse(
                text="reviewing",
                tool_calls=[_llm_tool_call(call_id="c1", name="grep")],
            ),
            _StubLLMResponse(text="done"),
        ]
    )
    executor = _build_executor(tools=tools, llm=llm)

    parent_ctx = _ctx(workspace_path=tmp_path)
    recording = _RecordingEmitter()
    parent_ctx.extras["subagent_progress_emitter"] = recording
    parent_ctx.extras["handoff_chain_id"] = "chain_xyz123"
    parent_ctx.extras["pending_handoff_source_subagent"] = "coder"

    await executor.run(manifest, "review the diff", parent_ctx, call_id="orig")

    assert len(recording.calls) > 0, "emitter must receive at least one item"
    for item in recording.calls:
        assert item.handoff_chain_id == "chain_xyz123"
        assert item.from_subagent == "coder"


@pytest.mark.asyncio
async def test_non_chain_dispatch_progress_item_has_none_chain_fields(
    tmp_path: Path, manifest: AgentManifest
) -> None:
    tools = ToolRegistry()
    tool = _CaptureTool("grep")
    tools.register(tool)

    llm = _ScriptedLLM(
        responses=[
            _StubLLMResponse(
                text="exploring",
                tool_calls=[_llm_tool_call(call_id="c1", name="grep")],
            ),
            _StubLLMResponse(text="done"),
        ]
    )
    executor = _build_executor(tools=tools, llm=llm)

    parent_ctx = _ctx(workspace_path=tmp_path)
    recording = _RecordingEmitter()
    parent_ctx.extras["subagent_progress_emitter"] = recording

    await executor.run(manifest, "explore", parent_ctx, call_id="orig")

    assert len(recording.calls) > 0
    for item in recording.calls:
        assert item.handoff_chain_id is None
        assert item.from_subagent is None


@pytest.mark.asyncio
async def test_chain_id_without_source_subagent_yields_none_from_subagent(
    tmp_path: Path, manifest: AgentManifest
) -> None:
    tools = ToolRegistry()
    tool = _CaptureTool("grep")
    tools.register(tool)

    llm = _ScriptedLLM(
        responses=[
            _StubLLMResponse(
                text="merging chains",
                tool_calls=[_llm_tool_call(call_id="c1", name="grep")],
            ),
            _StubLLMResponse(text="done"),
        ]
    )
    executor = _build_executor(tools=tools, llm=llm)

    parent_ctx = _ctx(workspace_path=tmp_path)
    recording = _RecordingEmitter()
    parent_ctx.extras["subagent_progress_emitter"] = recording
    parent_ctx.extras["handoff_chain_id"] = "chain_merged"

    await executor.run(manifest, "merged work", parent_ctx, call_id="orig")

    assert len(recording.calls) > 0
    for item in recording.calls:
        assert item.handoff_chain_id == "chain_merged"
        assert item.from_subagent is None
