"""Feishu CardKit subagents_status element unit tests for V1.5 Phase 2.

Spec: openspec/changes/add-multi-agent-delegate-v15-phase2/specs/multi-agent-delegate/spec.md
Design: openspec/changes/add-multi-agent-delegate-v15-phase2/design.md Decision 7.

The Feishu channel renders SubagentProgressBatch into a dedicated
'subagents_status' markdown element on the streaming card (Q5=C). Sequence
numbers are shared with the existing text streaming element under an
asyncio.Lock; the per-card vs per-element scope of CardKit's `sequence`
parameter is verified at smoke time (tasks.md §9.7).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from pyclaw.channels.feishu.streaming import (
    SUBAGENTS_STATUS_ELEMENT_ID,
    FeishuStreamingCard,
    StreamingConfig,
    render_subagents_markdown,
)
from pyclaw.models.agent import SubagentProgressBatch, SubagentProgressItem


def _item(
    name: str,
    status: str,
    current_tool: str | None = None,
    turn: int = 1,
    max_turns: int = 5,
    duration: float = 1.5,
    *,
    handoff_chain_id: str | None = None,
    from_subagent: str | None = None,
) -> SubagentProgressItem:
    return SubagentProgressItem(
        sub_session_id=f"ses#sub:{name}",
        subagent_name=name,
        turn=turn,
        max_turns=max_turns,
        partial_status=status,
        current_tool=current_tool,
        duration_so_far=duration,
        handoff_chain_id=handoff_chain_id,
        from_subagent=from_subagent,
    )


class TestRenderSubagentsMarkdown:
    def test_empty_batch_returns_empty_string(self) -> None:
        batch = SubagentProgressBatch(progress_batch_id="b", batch_seq=1, items=[])
        assert render_subagents_markdown(batch) == ""

    def test_single_subagent_running(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="b",
            batch_seq=1,
            items=[_item("oracle", "tool_running", current_tool="grep", duration=2.5)],
        )
        out = render_subagents_markdown(batch)
        assert "oracle" in out
        assert "grep" in out
        assert "1/5" in out
        assert "2.5s" in out

    def test_three_subagents_color_emojis(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="b",
            batch_seq=1,
            items=[
                _item("oracle", "tool_running", "grep"),
                _item("explore", "thinking"),
                _item("librarian", "completed"),
            ],
        )
        out = render_subagents_markdown(batch)
        assert "🟣" in out
        assert "🟢" in out
        assert "🔵" in out
        assert "Sub-agents (3)" in out

    def test_terminal_states_show_status_glyphs(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="b",
            batch_seq=1,
            items=[
                _item("oracle", "completed"),
                _item("explore", "failed"),
                _item("librarian", "aborted"),
            ],
        )
        out = render_subagents_markdown(batch)
        assert "✅" in out
        assert "❌" in out
        assert "⏹" in out

    def test_unknown_subagent_name_falls_back_to_gray(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="b",
            batch_seq=1,
            items=[_item("custom-bot", "tool_running", "bash")],
        )
        out = render_subagents_markdown(batch)
        assert "⚪" in out
        assert "custom-bot" in out

    def test_handoff_chain_renders_from_subagent_label(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="b",
            batch_seq=1,
            items=[
                _item(
                    "reviewer",
                    "tool_running",
                    current_tool="grep",
                    handoff_chain_id="chain-xyz",
                    from_subagent="coder",
                )
            ],
        )
        out = render_subagents_markdown(batch)
        assert "↳ from coder" in out
        assert "reviewer" in out

    def test_no_chain_context_does_not_render_handoff_label(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="b",
            batch_seq=1,
            items=[_item("reviewer", "tool_running", current_tool="grep")],
        )
        out = render_subagents_markdown(batch)
        assert "↳ from" not in out


class TestFeishuStreamingCardSubagents:
    def _make_card(self) -> tuple[FeishuStreamingCard, "_RecordingClient"]:
        client = _RecordingClient()
        card = FeishuStreamingCard(
            lark_client=client,
            reply_to_message_id="m1",
            streaming_config=StreamingConfig(),
        )
        card._card_id = "card-123"
        return card, client

    def test_initial_card_includes_subagents_status_element(self) -> None:
        card, _ = self._make_card()
        body = card._build_initial_card()
        elements = body["body"]["elements"]
        element_ids = {el["element_id"] for el in elements}
        assert "streaming_content" in element_ids
        assert SUBAGENTS_STATUS_ELEMENT_ID in element_ids
        assert SUBAGENTS_STATUS_ELEMENT_ID == "subagents_status"

    @pytest.mark.asyncio
    async def test_update_subagents_renders_markdown_with_palette(self) -> None:
        card, client = self._make_card()
        batch = SubagentProgressBatch(
            progress_batch_id="b",
            batch_seq=1,
            items=[
                _item("oracle", "tool_running", "grep"),
                _item("explore", "completed"),
            ],
        )
        await card.update_subagents(batch)

        assert client.acontent_calls, "expected acontent call for subagents_status"
        last = client.acontent_calls[-1]
        assert last["element_id"] == "subagents_status"
        body_content = last["content"]
        assert "oracle" in body_content
        assert "🟣" in body_content
        assert "✅" in body_content

    @pytest.mark.asyncio
    async def test_update_subagents_no_op_when_card_id_none(self) -> None:
        client = _RecordingClient()
        card = FeishuStreamingCard(
            lark_client=client,
            reply_to_message_id="m1",
        )
        batch = SubagentProgressBatch(progress_batch_id="b", batch_seq=1, items=[])
        await card.update_subagents(batch)
        assert client.acontent_calls == []

    @pytest.mark.asyncio
    async def test_seq_shared_lock_serializes_updates(self) -> None:
        """Per Q5/§9.7: shared self._seq under asyncio.Lock prevents race
        between text streaming and subagent-status concurrent updates."""
        import asyncio

        card, client = self._make_card()
        batch = SubagentProgressBatch(
            progress_batch_id="b",
            batch_seq=1,
            items=[_item("oracle", "tool_running", "grep")],
        )

        async def hammer_subagents() -> None:
            for _ in range(5):
                await card.update_subagents(batch)

        async def hammer_text() -> None:
            for i in range(5):
                await card._send_content_update(f"text-{i}")

        await asyncio.gather(hammer_subagents(), hammer_text())

        seqs = [call["sequence"] for call in client.acontent_calls]
        assert len(seqs) == 10
        assert sorted(seqs) == seqs
        assert len(set(seqs)) == 10


class _RecordingClient:
    def __init__(self) -> None:
        self.acontent_calls: list[dict[str, Any]] = []
        self.cardkit = SimpleNamespace(
            v1=SimpleNamespace(
                card=SimpleNamespace(
                    acreate=self._unused,
                    asettings=self._unused,
                ),
                card_element=SimpleNamespace(acontent=self._acontent),
            ),
        )
        self.im = SimpleNamespace(
            v1=SimpleNamespace(
                message=SimpleNamespace(areply=self._unused),
            ),
        )

    async def _unused(self, *args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(success=lambda: True, code=0, msg="", data=None)

    async def _acontent(self, req: Any) -> Any:
        self.acontent_calls.append(
            {
                "element_id": req.element_id,
                "content": req.request_body.content,
                "sequence": req.request_body.sequence,
            }
        )
        return SimpleNamespace(success=lambda: True, code=0, msg="")
