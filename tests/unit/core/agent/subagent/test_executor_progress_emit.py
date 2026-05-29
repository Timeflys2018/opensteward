"""Executor emit-point tests for V1.5 Phase 2 streaming sub-agent output.

Spec: openspec/changes/add-multi-agent-delegate-v15-phase2/specs/subagent-system/spec.md
Design: openspec/changes/add-multi-agent-delegate-v15-phase2/design.md Decision 1.

Three emit points per turn:
  EP1 (turn-start, after LLM completion): tool_calling if tools, else thinking
  EP2 (per-tool-dispatch start): tool_running with current_tool=name
  EP3 (per-tool-dispatch end): tool_calling with current_tool=null

Plus terminal events on loop exit: completed / failed / aborted.
Outer try/except in _loop guarantees terminal-event coverage even on
asyncio.CancelledError or arbitrary exceptions.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from pyclaw.core.agent.subagent import AgentManifest
from pyclaw.core.agent.subagent.executor import SubAgentExecutor
from pyclaw.core.agent.tools.registry import ToolContext, ToolRegistry
from pyclaw.core.agent.tools.subagent_progress_emitter import (
    SubagentProgressEmitter,
)
from pyclaw.infra.settings import SubAgentSettings
from pyclaw.models.agent import SubagentProgressBatch, SubagentProgressItem

from .test_executor import (
    _CaptureTool,
    _ScriptedLLM,
    _StubLLMResponse,
    _build_executor,
    _ctx,
    _llm_tool_call,
)


class _CapturingSink:
    def __init__(self) -> None:
        self.batches: list[SubagentProgressBatch] = []

    async def __call__(self, batch: SubagentProgressBatch) -> None:
        self.batches.append(batch)


def _all_items(sink: _CapturingSink) -> list[SubagentProgressItem]:
    items: list[SubagentProgressItem] = []
    for batch in sink.batches:
        items.extend(batch.items)
    return items


def _ctx_with_emitter(
    *,
    workspace_path: Path,
    emitter: SubagentProgressEmitter,
    session_id: str = "ses_main",
) -> ToolContext:
    parent = _ctx(workspace_path=workspace_path, session_id=session_id)
    parent.extras["subagent_progress_emitter"] = emitter
    return parent


@pytest.fixture
def manifest() -> AgentManifest:
    return AgentManifest(
        name="oracle",
        description="test",
        max_turns=4,
        timeout_seconds=10,
        system_prompt="You are oracle.",
        omit_memory_context=True,
    )


@pytest.fixture
def manifest_omitted() -> AgentManifest:
    return AgentManifest(
        name="silent-summary",
        description="token-economy",
        max_turns=4,
        timeout_seconds=10,
        system_prompt="Summarize.",
        omit_memory_context=True,
        omit_streaming_progress=True,
    )


@pytest.fixture
def sink() -> _CapturingSink:
    return _CapturingSink()


@pytest.fixture
def emitter(sink: _CapturingSink) -> SubagentProgressEmitter:
    return SubagentProgressEmitter(
        progress_batch_id="batch-test",
        sink=sink,
        flush_interval_s=10.0,
    )


class _RecordingEmitter:
    """Test double that records every update() without coalescing.

    The real SubagentProgressEmitter coalesces by sub_session_id (keeping
    only the latest state per sibling), so unit-testing whether each
    individual emit point fires requires bypassing that coalescing.
    """

    def __init__(self) -> None:
        self.calls: list[SubagentProgressItem] = []

    def update(self, item: SubagentProgressItem) -> None:
        self.calls.append(item)


@pytest.mark.asyncio
async def test_emit_tool_calling_at_turn_start_when_llm_returns_tools(
    tmp_path: Path,
    manifest: AgentManifest,
) -> None:
    tools = ToolRegistry()
    tool = _CaptureTool("grep")
    tools.register(tool)

    llm = _ScriptedLLM(
        responses=[
            _StubLLMResponse(
                text="planning",
                tool_calls=[_llm_tool_call(call_id="c1", name="grep")],
            ),
            _StubLLMResponse(text="done"),
        ]
    )
    executor = _build_executor(tools=tools, llm=llm)

    recording = _RecordingEmitter()
    parent_ctx = _ctx(workspace_path=tmp_path)
    parent_ctx.extras["subagent_progress_emitter"] = recording

    await executor.run(manifest, "find auth", parent_ctx, call_id="orig")

    statuses = [it.partial_status for it in recording.calls]
    assert statuses[0] == "tool_calling"
    assert any(
        it.partial_status == "tool_running" and it.current_tool == "grep"
        for it in recording.calls
    )
    assert any(it.partial_status == "tool_calling" and it.current_tool is None
               for it in recording.calls[1:])
    assert recording.calls[-1].partial_status == "completed"


@pytest.mark.asyncio
async def test_emit_thinking_when_llm_returns_no_tools(
    tmp_path: Path,
    manifest: AgentManifest,
) -> None:
    llm = _ScriptedLLM(responses=[_StubLLMResponse(text="answer")])
    tools = ToolRegistry()
    executor = _build_executor(tools=tools, llm=llm)

    recording = _RecordingEmitter()
    parent_ctx = _ctx(workspace_path=tmp_path)
    parent_ctx.extras["subagent_progress_emitter"] = recording

    await executor.run(manifest, "easy task", parent_ctx, call_id="orig")

    statuses = [it.partial_status for it in recording.calls]
    assert "thinking" in statuses
    assert statuses[-1] == "completed"


@pytest.mark.asyncio
async def test_emit_completed_terminal_on_success(
    tmp_path: Path,
    manifest: AgentManifest,
    sink: _CapturingSink,
    emitter: SubagentProgressEmitter,
) -> None:
    llm = _ScriptedLLM(responses=[_StubLLMResponse(text="done")])
    executor = _build_executor(tools=ToolRegistry(), llm=llm)
    parent_ctx = _ctx_with_emitter(workspace_path=tmp_path, emitter=emitter)

    await executor.run(manifest, "task", parent_ctx, call_id="orig")
    await emitter.flush_final()

    items = _all_items(sink)
    assert items, "expected at least one terminal event"
    assert items[-1].partial_status == "completed"


@pytest.mark.asyncio
async def test_emit_failed_terminal_on_max_turns(
    tmp_path: Path,
    sink: _CapturingSink,
    emitter: SubagentProgressEmitter,
) -> None:
    short_manifest = AgentManifest(
        name="oracle",
        description="x",
        max_turns=1,
        timeout_seconds=10,
        system_prompt="x",
        omit_memory_context=True,
    )
    tools = ToolRegistry()
    tool = _CaptureTool("grep")
    tools.register(tool)

    llm = _ScriptedLLM(
        responses=[
            _StubLLMResponse(
                text="loop",
                tool_calls=[_llm_tool_call(call_id="c1", name="grep")],
            ),
        ]
    )
    executor = _build_executor(tools=tools, llm=llm)
    parent_ctx = _ctx_with_emitter(workspace_path=tmp_path, emitter=emitter)

    await executor.run(short_manifest, "task", parent_ctx, call_id="orig")
    await emitter.flush_final()

    items = _all_items(sink)
    assert items[-1].partial_status == "failed"


@pytest.mark.asyncio
async def test_emit_aborted_terminal_on_parent_abort(
    tmp_path: Path,
    manifest: AgentManifest,
    sink: _CapturingSink,
    emitter: SubagentProgressEmitter,
) -> None:
    abort = asyncio.Event()
    abort.set()
    parent_ctx = _ctx_with_emitter(workspace_path=tmp_path, emitter=emitter)
    parent_ctx = ToolContext(
        workspace_id=parent_ctx.workspace_id,
        workspace_path=parent_ctx.workspace_path,
        session_id=parent_ctx.session_id,
        abort=abort,
        extras=parent_ctx.extras,
        sandbox_policy=parent_ctx.sandbox_policy,
        subagent_depth=parent_ctx.subagent_depth,
    )

    llm = _ScriptedLLM(responses=[_StubLLMResponse(text="never reached")])
    executor = _build_executor(tools=ToolRegistry(), llm=llm)

    await executor.run(manifest, "task", parent_ctx, call_id="orig")
    await emitter.flush_final()

    items = _all_items(sink)
    assert items, "expected terminal event even when aborted at turn-start"
    assert items[-1].partial_status == "aborted"


@pytest.mark.asyncio
async def test_no_emit_when_emitter_absent_v1_byte_identical(
    tmp_path: Path,
    manifest: AgentManifest,
) -> None:
    llm = _ScriptedLLM(responses=[_StubLLMResponse(text="answer")])
    executor = _build_executor(tools=ToolRegistry(), llm=llm)
    parent_ctx = _ctx(workspace_path=tmp_path)
    assert "subagent_progress_emitter" not in parent_ctx.extras

    result = await executor.run(manifest, "task", parent_ctx, call_id="orig")
    assert result.outcome == "success"


@pytest.mark.asyncio
async def test_no_emit_when_omit_streaming_progress_true(
    tmp_path: Path,
    manifest_omitted: AgentManifest,
    sink: _CapturingSink,
    emitter: SubagentProgressEmitter,
) -> None:
    llm = _ScriptedLLM(responses=[_StubLLMResponse(text="summary")])
    executor = _build_executor(tools=ToolRegistry(), llm=llm)
    parent_ctx = _ctx_with_emitter(workspace_path=tmp_path, emitter=emitter)

    await executor.run(manifest_omitted, "task", parent_ctx, call_id="orig")
    await emitter.flush_final()

    items = _all_items(sink)
    assert items == [], (
        "omit_streaming_progress=True must skip ALL emits including terminal"
    )


@pytest.mark.asyncio
async def test_emit_failure_does_not_break_dispatch(
    tmp_path: Path,
    manifest: AgentManifest,
) -> None:
    class _BrokenEmitter:
        def update(self, item: SubagentProgressItem) -> None:
            raise RuntimeError("simulated emitter failure")

    llm = _ScriptedLLM(responses=[_StubLLMResponse(text="answer")])
    executor = _build_executor(tools=ToolRegistry(), llm=llm)
    parent_ctx = _ctx(workspace_path=tmp_path)
    parent_ctx.extras["subagent_progress_emitter"] = _BrokenEmitter()

    result = await executor.run(manifest, "task", parent_ctx, call_id="orig")
    assert result.outcome == "success"
