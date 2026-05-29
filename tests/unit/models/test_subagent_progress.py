"""Schema tests for V1.5 Phase 2 SubagentProgress events.

Spec: openspec/changes/add-multi-agent-delegate-v15-phase2/specs/multi-agent-delegate/spec.md
Design: openspec/changes/add-multi-agent-delegate-v15-phase2/design.md Decision 4.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from pyclaw.models.agent import (
    AgentEvent,
    SubagentProgressBatch,
    SubagentProgressItem,
)


class TestSubagentProgressItem:
    def test_required_fields_present(self) -> None:
        item = SubagentProgressItem(
            sub_session_id="ses_x#sub:abc",
            subagent_name="oracle",
            turn=2,
            max_turns=10,
            partial_status="tool_running",
            current_tool="grep",
            duration_so_far=5.6,
        )
        assert item.sub_session_id == "ses_x#sub:abc"
        assert item.subagent_name == "oracle"
        assert item.turn == 2
        assert item.max_turns == 10
        assert item.partial_status == "tool_running"
        assert item.current_tool == "grep"
        assert item.duration_so_far == 5.6

    def test_current_tool_defaults_to_none(self) -> None:
        item = SubagentProgressItem(
            sub_session_id="ses_x#sub:abc",
            subagent_name="oracle",
            turn=1,
            max_turns=10,
            partial_status="tool_calling",
            duration_so_far=1.0,
        )
        assert item.current_tool is None

    def test_six_partial_status_values_accepted(self) -> None:
        for status in (
            "thinking",
            "tool_calling",
            "tool_running",
            "completed",
            "failed",
            "aborted",
        ):
            item = SubagentProgressItem(
                sub_session_id="s",
                subagent_name="oracle",
                turn=1,
                max_turns=5,
                partial_status=status,
                duration_so_far=0.0,
            )
            assert item.partial_status == status

    def test_invalid_partial_status_rejected(self) -> None:
        with pytest.raises(ValidationError):
            SubagentProgressItem(
                sub_session_id="s",
                subagent_name="oracle",
                turn=1,
                max_turns=5,
                partial_status="bogus",
                duration_so_far=0.0,
            )

    def test_does_not_carry_tokens_so_far(self) -> None:
        with pytest.raises(ValidationError):
            SubagentProgressItem(
                sub_session_id="s",
                subagent_name="oracle",
                turn=1,
                max_turns=5,
                partial_status="thinking",
                duration_so_far=0.0,
                tokens_so_far=100,
            )

    def test_does_not_carry_partial_text(self) -> None:
        with pytest.raises(ValidationError):
            SubagentProgressItem(
                sub_session_id="s",
                subagent_name="oracle",
                turn=1,
                max_turns=5,
                partial_status="thinking",
                duration_so_far=0.0,
                partial_text="hello",
            )


class TestSubagentProgressBatch:
    def _make_item(self, name: str = "oracle") -> SubagentProgressItem:
        return SubagentProgressItem(
            sub_session_id=f"ses_x#sub:{name}",
            subagent_name=name,
            turn=1,
            max_turns=5,
            partial_status="thinking",
            duration_so_far=0.5,
        )

    def test_required_fields(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="abcd1234",
            batch_seq=1,
            items=[self._make_item("oracle"), self._make_item("explore")],
        )
        assert batch.progress_batch_id == "abcd1234"
        assert batch.batch_seq == 1
        assert len(batch.items) == 2
        assert batch.items[0].subagent_name == "oracle"

    def test_empty_items_allowed(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="abcd1234",
            batch_seq=1,
            items=[],
        )
        assert batch.items == []

    def test_batch_seq_must_be_positive_int(self) -> None:
        with pytest.raises(ValidationError):
            SubagentProgressBatch(
                progress_batch_id="abcd",
                batch_seq=-1,
                items=[],
            )

    def test_event_type_discriminator(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="abcd",
            batch_seq=1,
            items=[],
        )
        assert batch.type == "subagent_progress"


class TestAgentEventUnion:
    def test_subagent_progress_batch_in_union(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="abcd",
            batch_seq=1,
            items=[],
        )
        union: AgentEvent = batch
        assert union is batch
