from __future__ import annotations

from pyclaw.models.agent import SubagentProgressBatch, SubagentProgressItem


def _item(
    *,
    handoff_chain_id: str | None = None,
    from_subagent: str | None = None,
) -> SubagentProgressItem:
    return SubagentProgressItem(
        sub_session_id="ses#sub:abc",
        subagent_name="reviewer",
        turn=1,
        max_turns=5,
        partial_status="tool_running",
        current_tool="grep",
        duration_so_far=2.5,
        handoff_chain_id=handoff_chain_id,
        from_subagent=from_subagent,
    )


class TestSubagentProgressPayload:
    def test_chain_fields_present_in_model_dump_when_set(self) -> None:
        item = _item(handoff_chain_id="chain-xyz", from_subagent="coder")
        dumped = item.model_dump()
        assert dumped["handoff_chain_id"] == "chain-xyz"
        assert dumped["from_subagent"] == "coder"

    def test_chain_fields_null_in_dump_when_unset(self) -> None:
        item = _item()
        dumped = item.model_dump()
        assert dumped["handoff_chain_id"] is None
        assert dumped["from_subagent"] is None

    def test_batch_payload_includes_chain_fields_per_item(self) -> None:
        batch = SubagentProgressBatch(
            progress_batch_id="batch-1",
            batch_seq=1,
            items=[
                _item(handoff_chain_id="chain-a", from_subagent="coder"),
                _item(),
            ],
        )
        payload = {
            "progress_batch_id": batch.progress_batch_id,
            "batch_seq": batch.batch_seq,
            "items": [it.model_dump() for it in batch.items],
        }
        assert payload["items"][0]["handoff_chain_id"] == "chain-a"
        assert payload["items"][0]["from_subagent"] == "coder"
        assert payload["items"][1]["handoff_chain_id"] is None
        assert payload["items"][1]["from_subagent"] is None
