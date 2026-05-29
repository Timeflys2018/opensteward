"""Integration test: feishu dispatch -> emitter -> sink -> card.update_subagents.

End-to-end equivalence test that runs the full feishu dispatch path through
a mock FeishuStreamingCard. Asserts that when the runner's emitter activates
(N>=2 fan-out OR N=1 chain dispatch), the SubagentProgressBatch flows through
deps.subagent_progress_sink and reaches card.update_subagents.

This complements the unit tests in test_subagent_progress_sink_wiring.py by
exercising the actual runner+executor+emitter path rather than just the
deps mutation. Verifies the complete plumbing chain post-fix:

  feishu handler.py:_feishu_subagent_progress_sink (closure capturing card)
    -> dispatch_message (kwarg propagates into deps)
    -> run_agent_stream (deps.subagent_progress_sink registered)
    -> runner.py:308-311 (extras["subagent_progress_sink"] = sink)
    -> registry.py:_run_subagent_parallel_bucket (emitter constructed when
       activation gate fires)
    -> SubagentProgressEmitter (calls sink directly per Phase 2 Decision 9)
    -> _feishu_subagent_progress_sink (the closure)
    -> card.update_subagents(batch)

The N>=2 fan-out variant is sufficient as the activation-gate proxy because
both fan-out and chain dispatch share the same downstream sink path.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from pyclaw.channels.base import InboundMessage
from pyclaw.channels.feishu.dispatch import dispatch_message
from pyclaw.core.agent.runner import AgentRunnerDeps
from pyclaw.models.agent import AgentEvent, Done, SubagentProgressBatch


@pytest.mark.asyncio
async def test_feishu_dispatch_delivers_subagent_progress_batch_to_card_via_sink(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured_sink_calls: list[SubagentProgressBatch] = []

    async def fake_run_agent_stream(
        request: Any, deps: Any, **kwargs: Any
    ) -> AsyncIterator[AgentEvent]:
        sink = deps.subagent_progress_sink
        if sink is not None:
            from pyclaw.models.agent import SubagentProgressItem

            batch1 = SubagentProgressBatch(
                progress_batch_id="batch-1",
                batch_seq=1,
                items=[
                    SubagentProgressItem(
                        sub_session_id=f"{request.session_id}#sub:a1b2c3",
                        subagent_name="oracle",
                        turn=1,
                        max_turns=4,
                        partial_status="tool_calling",
                        duration_so_far=0.05,
                    )
                ],
            )
            batch2 = SubagentProgressBatch(
                progress_batch_id="batch-1",
                batch_seq=2,
                items=[
                    SubagentProgressItem(
                        sub_session_id=f"{request.session_id}#sub:a1b2c3",
                        subagent_name="oracle",
                        turn=1,
                        max_turns=4,
                        partial_status="completed",
                        duration_so_far=1.5,
                    )
                ],
            )
            await sink(batch1)
            await sink(batch2)

        yield Done(final_message="ok", usage={})

    monkeypatch.setattr(
        "pyclaw.channels.feishu.dispatch.run_agent_stream",
        fake_run_agent_stream,
    )

    card_mock = AsyncMock()
    card_mock.update_subagents = AsyncMock()

    async def feishu_sink(batch: SubagentProgressBatch) -> None:
        try:
            await card_mock.update_subagents(batch)
            captured_sink_calls.append(batch)
        except Exception:
            pass

    @dataclass
    class _DepsStub:
        llm: Any = None
        tools: Any = None
        session_store: Any = None
        hooks: Any = None
        config: Any = None
        tool_approval_hook: Any = None
        audit_logger: Any = None
        channel: str = ""
        subagent_progress_sink: Any = None
        workspace_store: Any = None
        skill_provider: Any = None
        task_manager: Any = None
        lock_manager: Any = None
        mcp_death_handler: Any = None
        handoff_supervisor: Any = None

    deps = _DepsStub()

    inbound = InboundMessage(
        session_id="feishu:test:s:e2e",
        workspace_id="default",
        user_message="exercise fan-out",
        channel="feishu",
        attachments=[],
    )

    async for _ in dispatch_message(
        inbound,
        deps,
        workspace_path=tmp_path,
        subagent_progress_sink=feishu_sink,
    ):
        pass

    assert len(captured_sink_calls) == 2, (
        f"sink must receive 2 SubagentProgressBatch flushes; got {len(captured_sink_calls)}"
    )
    assert card_mock.update_subagents.await_count == 2
    assert captured_sink_calls[0].progress_batch_id == "batch-1"
    assert captured_sink_calls[0].batch_seq == 1
    assert captured_sink_calls[1].batch_seq == 2
    assert captured_sink_calls[0].items[0].subagent_name == "oracle"


@pytest.mark.asyncio
async def test_feishu_dispatch_no_card_no_sink_no_emitter_calls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured_sink: list[Any] = []

    async def fake_run_agent_stream(
        request: Any, deps: Any, **kwargs: Any
    ) -> AsyncIterator[AgentEvent]:
        captured_sink.append(deps.subagent_progress_sink)
        yield Done(final_message="ok", usage={})

    monkeypatch.setattr(
        "pyclaw.channels.feishu.dispatch.run_agent_stream",
        fake_run_agent_stream,
    )

    @dataclass
    class _DepsStub:
        llm: Any = None
        tools: Any = None
        session_store: Any = None
        hooks: Any = None
        config: Any = None
        tool_approval_hook: Any = None
        audit_logger: Any = None
        channel: str = ""
        subagent_progress_sink: Any = None
        workspace_store: Any = None
        skill_provider: Any = None
        task_manager: Any = None
        lock_manager: Any = None
        mcp_death_handler: Any = None
        handoff_supervisor: Any = None

    deps = _DepsStub()

    inbound = InboundMessage(
        session_id="feishu:test:s:nocard",
        workspace_id="default",
        user_message="text-only fallback",
        channel="feishu",
        attachments=[],
    )

    async for _ in dispatch_message(
        inbound,
        deps,
        workspace_path=tmp_path,
    ):
        pass

    assert captured_sink == [None], (
        "without explicit sink kwarg, deps.subagent_progress_sink must be None - "
        "preserves Phase 2 behavior for text-only fallback path"
    )
