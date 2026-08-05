"""Tests for SDK events re-export."""

from __future__ import annotations

from unione.events import (
    AgentEvent,
    Done,
    ErrorEvent,
    SubagentProgressBatch,
    TextChunk,
    ToolApprovalRequest,
    ToolCallEnd,
    ToolCallStart,
)
from unione.models.agent import (
    Done as ModelDone,
    ErrorEvent as ModelErrorEvent,
    TextChunk as ModelTextChunk,
    ToolCallEnd as ModelToolCallEnd,
    ToolCallStart as ModelToolCallStart,
)


class TestEventsReExport:
    def test_text_chunk_is_same_class(self) -> None:
        assert TextChunk is ModelTextChunk

    def test_tool_call_start_is_same_class(self) -> None:
        assert ToolCallStart is ModelToolCallStart

    def test_tool_call_end_is_same_class(self) -> None:
        assert ToolCallEnd is ModelToolCallEnd

    def test_done_is_same_class(self) -> None:
        assert Done is ModelDone

    def test_error_event_is_same_class(self) -> None:
        assert ErrorEvent is ModelErrorEvent

    def test_all_event_types_importable(self) -> None:
        assert TextChunk is not None
        assert ToolCallStart is not None
        assert ToolCallEnd is not None
        assert Done is not None
        assert ErrorEvent is not None
        assert ToolApprovalRequest is not None
        assert SubagentProgressBatch is not None
        assert AgentEvent is not None
