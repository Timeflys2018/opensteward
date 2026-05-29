"""Test that stream_agent_reply does NOT inline ToolCallStart events into card text.

Regression test for the mid-stream rendering bug where LLM-generated H1 headings
collided with appended `🔧 sub_agent...` strings to produce oversized,
visually noisy CardKit output (e.g. "# 第一步 \n🔧 sub_agent..." rendering
as a giant H1 with tool noise mid-paragraph).

Mirrors the Web SPA pattern (chat.py:564-574) where tool call signals go via
a dedicated SSE event channel rather than being merged into the streaming
message body.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import pytest

from pyclaw.channels.feishu.handler import stream_agent_reply
from pyclaw.models import (
    AgentEvent,
    Done,
    TextChunk,
    ToolCallStart,
)


async def _aiter(events: list[AgentEvent]) -> AsyncIterator[AgentEvent]:
    for ev in events:
        yield ev


@pytest.mark.asyncio
async def test_toolcallstart_does_not_inline_into_card_update() -> None:
    card = AsyncMock()
    card.update = AsyncMock()
    card.finish = AsyncMock()

    fallback = AsyncMock()

    events: list[AgentEvent] = [
        TextChunk(text="Hello "),
        ToolCallStart(tool_call_id="t1", name="sub_agent", arguments={}),
        TextChunk(text="world"),
        Done(final_message="Hello world", usage={}),
    ]

    await stream_agent_reply(_aiter(events), card, fallback)

    update_texts = [call.args[0] for call in card.update.await_args_list]
    for text in update_texts:
        assert "🔧" not in text, (
            f"card.update text MUST NOT contain tool emoji from ToolCallStart inlining; "
            f"got: {text!r}"
        )
        assert "sub_agent..." not in text, (
            f"card.update text MUST NOT contain inlined tool name; got: {text!r}"
        )

    assert update_texts == ["Hello ", "Hello world"], (
        f"expected exactly two TextChunk-driven updates with clean accumulated text, "
        f"got: {update_texts}"
    )

    card.finish.assert_awaited_once_with("Hello world")


@pytest.mark.asyncio
async def test_toolcallstart_burst_no_card_update_calls() -> None:
    """A burst of ToolCallStart events alone (no TextChunk) MUST NOT call card.update.

    Previously each ToolCallStart triggered a card.update with mutated text,
    producing rendering churn; now they are silently consumed.
    """
    card = AsyncMock()
    card.update = AsyncMock()
    card.finish = AsyncMock()

    fallback = AsyncMock()

    events: list[AgentEvent] = [
        ToolCallStart(tool_call_id="t1", name="sub_agent", arguments={}),
        ToolCallStart(tool_call_id="t2", name="reduce_subagent_results", arguments={}),
        ToolCallStart(tool_call_id="t3", name="request_handoff", arguments={}),
        Done(final_message="", usage={}),
    ]

    await stream_agent_reply(_aiter(events), card, fallback)

    assert card.update.await_count == 0, (
        f"ToolCallStart bursts must produce ZERO card.update calls; "
        f"got {card.update.await_count}"
    )
    card.finish.assert_awaited_once_with("")


@pytest.mark.asyncio
async def test_textchunk_unaffected_by_toolcallstart_silence_change() -> None:
    """Regression guard: TextChunk handling unchanged after the fix."""
    card = AsyncMock()
    card.update = AsyncMock()
    card.finish = AsyncMock()

    fallback = AsyncMock()

    events: list[AgentEvent] = [
        TextChunk(text="The "),
        TextChunk(text="quick "),
        TextChunk(text="brown fox"),
        Done(final_message="The quick brown fox", usage={}),
    ]

    await stream_agent_reply(_aiter(events), card, fallback)

    assert card.update.await_count == 3
    update_texts = [call.args[0] for call in card.update.await_args_list]
    assert update_texts == ["The ", "The quick ", "The quick brown fox"]
    card.finish.assert_awaited_once_with("The quick brown fox")
