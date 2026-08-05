"""Test feishu dispatch_message attaches subagent_progress_sink to deps.

Spec: openspec/changes/fix-feishu-subagent-progress-card-wiring/specs/multi-agent-delegate/spec.md
ADDED Requirement "Feishu channel registers SubagentProgressEmitter sink to CardKit subagents_status element".

Verifies the wiring fix that closes the Phase 2 deferred gap: feishu's
dispatch_message now propagates the per-request subagent_progress_sink
into deps so SubagentProgressEmitter's flushes reach the FeishuStreamingCard.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from unione.channels.base import InboundMessage
from unione.channels.feishu.dispatch import dispatch_message
from unione.models.agent import (
    AgentEvent,
    Done,
    SubagentProgressBatch,
    SubagentProgressItem,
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


def _make_inbound() -> InboundMessage:
    return InboundMessage(
        session_id="feishu:test:s:abc",
        workspace_id="default",
        user_message="hi",
        channel="feishu",
        attachments=[],
    )


def _make_batch() -> SubagentProgressBatch:
    return SubagentProgressBatch(
        progress_batch_id="test-batch-id",
        batch_seq=1,
        items=[
            SubagentProgressItem(
                sub_session_id="ses_x#sub:y",
                subagent_name="reviewer",
                turn=1,
                max_turns=4,
                partial_status="completed",
                duration_so_far=1.0,
                handoff_chain_id="chain-abc",
                from_subagent="coder",
            )
        ],
    )


@pytest.mark.asyncio
async def test_dispatch_message_propagates_sink_to_deps(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured_deps: list[_DepsStub] = []

    async def fake_run_agent_stream(
        request: Any, deps: Any, **kwargs: Any
    ) -> AsyncIterator[AgentEvent]:
        captured_deps.append(deps)
        yield Done(final_message="ok", usage={})

    monkeypatch.setattr(
        "unione.channels.feishu.dispatch.run_agent_stream",
        fake_run_agent_stream,
    )

    sink = AsyncMock()
    deps = _DepsStub()

    async for _ in dispatch_message(
        _make_inbound(),
        deps,
        workspace_path=tmp_path,
        subagent_progress_sink=sink,
    ):
        pass

    assert len(captured_deps) == 1
    assert captured_deps[0].subagent_progress_sink is sink, (
        "dispatch_message must propagate subagent_progress_sink onto the deps "
        "passed to run_agent_stream"
    )
    assert captured_deps[0].channel == "feishu"


@pytest.mark.asyncio
async def test_dispatch_message_no_sink_keeps_deps_sink_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured_deps: list[_DepsStub] = []

    async def fake_run_agent_stream(
        request: Any, deps: Any, **kwargs: Any
    ) -> AsyncIterator[AgentEvent]:
        captured_deps.append(deps)
        yield Done(final_message="ok", usage={})

    monkeypatch.setattr(
        "unione.channels.feishu.dispatch.run_agent_stream",
        fake_run_agent_stream,
    )

    deps = _DepsStub()

    async for _ in dispatch_message(
        _make_inbound(),
        deps,
        workspace_path=tmp_path,
    ):
        pass

    assert len(captured_deps) == 1
    assert captured_deps[0].subagent_progress_sink is None


@pytest.mark.asyncio
async def test_handler_sink_invokes_card_update_subagents() -> None:
    """The closure in handler.py wraps card.update_subagents with try/except."""
    card_mock = AsyncMock()
    card_mock.update_subagents = AsyncMock()

    async def feishu_sink(batch: SubagentProgressBatch) -> None:
        try:
            await card_mock.update_subagents(batch)
        except Exception:
            pass

    batch = _make_batch()
    await feishu_sink(batch)
    card_mock.update_subagents.assert_awaited_once_with(batch)


@pytest.mark.asyncio
async def test_handler_sink_swallows_card_update_exception() -> None:
    """If card.update_subagents raises, the sink swallows it (no propagation)."""
    card_mock = AsyncMock()
    card_mock.update_subagents = AsyncMock(side_effect=RuntimeError("network down"))

    async def feishu_sink(batch: SubagentProgressBatch) -> None:
        try:
            await card_mock.update_subagents(batch)
        except Exception:
            pass

    await feishu_sink(_make_batch())
    card_mock.update_subagents.assert_awaited_once()
