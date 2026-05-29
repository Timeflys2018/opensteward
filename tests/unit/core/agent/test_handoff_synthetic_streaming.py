from __future__ import annotations

from pyclaw.core.agent.handoff_supervisor import CapExceededInfo
from pyclaw.core.agent.runner import _emit_cap_exceeded_synthetic_progress
from pyclaw.models.agent import SubagentProgressBatch


class _CapturingSink:
    def __init__(self) -> None:
        self.batches: list[SubagentProgressBatch] = []

    async def __call__(self, batch: SubagentProgressBatch) -> None:
        self.batches.append(batch)


import pytest


class TestSyntheticCapExceededProgress:
    @pytest.mark.asyncio
    async def test_synthetic_item_uses_namespace_prefix(self) -> None:
        sink = _CapturingSink()
        info = CapExceededInfo(
            handoff_chain_id="chain-x",
            requested_target="reviewer",
            requested_task_preview="review",
            source_subagent="coder",
            effective_hop_count=5,
            cap=5,
        )
        await _emit_cap_exceeded_synthetic_progress(
            sink=sink, cap_info_by_call={"c1": info}
        )
        assert len(sink.batches) == 1
        batch = sink.batches[0]
        assert len(batch.items) == 1
        item = batch.items[0]
        assert item.subagent_name == "$synthetic:chain_cap_exceeded:reviewer"
        assert item.partial_status == "failed"
        assert item.handoff_chain_id == "chain-x"
        assert item.from_subagent == "coder"

    @pytest.mark.asyncio
    async def test_multiple_cap_exceeded_calls_in_one_batch(self) -> None:
        sink = _CapturingSink()
        info_a = CapExceededInfo(
            handoff_chain_id="chain-a",
            requested_target="reviewer",
            requested_task_preview="review a",
            source_subagent="coder-a",
            effective_hop_count=5,
            cap=5,
        )
        info_b = CapExceededInfo(
            handoff_chain_id="chain-b",
            requested_target="reviewer",
            requested_task_preview="review b",
            source_subagent="coder-b",
            effective_hop_count=5,
            cap=5,
        )
        await _emit_cap_exceeded_synthetic_progress(
            sink=sink, cap_info_by_call={"c1": info_a, "c2": info_b}
        )
        assert len(sink.batches) == 1
        assert len(sink.batches[0].items) == 2

    @pytest.mark.asyncio
    async def test_empty_input_no_emission(self) -> None:
        sink = _CapturingSink()
        await _emit_cap_exceeded_synthetic_progress(
            sink=sink, cap_info_by_call={}
        )
        assert sink.batches == []

    @pytest.mark.asyncio
    async def test_synthetic_namespace_prefix_distinguishes_from_real(
        self,
    ) -> None:
        sink = _CapturingSink()
        info = CapExceededInfo(
            handoff_chain_id="chain-x",
            requested_target="reviewer",
            requested_task_preview="t",
            source_subagent="coder",
            effective_hop_count=5,
            cap=5,
        )
        await _emit_cap_exceeded_synthetic_progress(
            sink=sink, cap_info_by_call={"c1": info}
        )
        item = sink.batches[0].items[0]
        assert item.subagent_name.startswith("$synthetic:")
        assert ":" in item.subagent_name
        assert not item.subagent_name.startswith("[")
