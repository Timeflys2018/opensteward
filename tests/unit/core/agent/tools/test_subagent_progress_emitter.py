"""Unit tests for SubagentProgressEmitter.

Spec: openspec/changes/add-multi-agent-delegate-v15-phase2/specs/multi-agent-delegate/spec.md
Design: openspec/changes/add-multi-agent-delegate-v15-phase2/design.md Decisions 2 + 3.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from pyclaw.core.agent.tools.subagent_progress_emitter import (
    SubagentProgressEmitter,
)
from pyclaw.models.agent import SubagentProgressBatch, SubagentProgressItem


def _item(name: str = "oracle", status: str = "tool_running") -> SubagentProgressItem:
    return SubagentProgressItem(
        sub_session_id=f"ses_x#sub:{name}",
        subagent_name=name,
        turn=1,
        max_turns=5,
        partial_status=status,
        duration_so_far=0.0,
    )


class _RecordingSink:
    def __init__(self) -> None:
        self.batches: list[SubagentProgressBatch] = []
        self.delay_seconds = 0.0

    async def __call__(self, batch: SubagentProgressBatch) -> None:
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        self.batches.append(batch)


def _make_emitter(
    sink: Callable[[SubagentProgressBatch], Awaitable[None]] | None,
    *,
    flush_interval_s: float = 0.05,
) -> SubagentProgressEmitter:
    return SubagentProgressEmitter(
        progress_batch_id="abcd1234",
        sink=sink,
        flush_interval_s=flush_interval_s,
    )


@pytest.mark.asyncio
async def test_high_frequency_emits_coalesce_to_one_batch_per_window() -> None:
    sink = _RecordingSink()
    emitter = _make_emitter(sink, flush_interval_s=0.1)
    task = asyncio.create_task(emitter._flush_loop())
    try:
        for i in range(50):
            emitter.update(_item(name=f"sub-{i % 3}"))
        await asyncio.sleep(0.15)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    assert len(sink.batches) >= 1
    last = sink.batches[-1]
    assert {item.subagent_name for item in last.items} == {"sub-0", "sub-1", "sub-2"}


@pytest.mark.asyncio
async def test_idle_emitter_does_not_call_sink() -> None:
    sink = _RecordingSink()
    emitter = _make_emitter(sink, flush_interval_s=0.05)
    task = asyncio.create_task(emitter._flush_loop())
    try:
        await asyncio.sleep(0.18)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    assert sink.batches == []


@pytest.mark.asyncio
async def test_overwrite_per_sub_session_id() -> None:
    sink = _RecordingSink()
    emitter = _make_emitter(sink, flush_interval_s=0.05)
    emitter.update(_item("oracle", status="thinking"))
    emitter.update(_item("oracle", status="tool_running"))
    emitter.update(_item("oracle", status="completed"))
    await emitter.flush_final()
    assert len(sink.batches) == 1
    assert len(sink.batches[0].items) == 1
    assert sink.batches[0].items[0].partial_status == "completed"


@pytest.mark.asyncio
async def test_batch_seq_monotonic() -> None:
    sink = _RecordingSink()
    emitter = _make_emitter(sink, flush_interval_s=0.05)
    for i in range(5):
        emitter.update(_item(f"name-{i}"))
        await emitter.flush_final()
    seqs = [batch.batch_seq for batch in sink.batches]
    assert seqs == [1, 2, 3, 4, 5]


@pytest.mark.asyncio
async def test_flush_final_drains_pending() -> None:
    sink = _RecordingSink()
    emitter = _make_emitter(sink, flush_interval_s=10.0)
    emitter.update(_item("oracle"))
    await emitter.flush_final()
    assert len(sink.batches) == 1
    assert sink.batches[0].items[0].subagent_name == "oracle"


@pytest.mark.asyncio
async def test_sink_none_silently_ignored() -> None:
    emitter = _make_emitter(sink=None)
    emitter.update(_item("oracle"))
    await emitter.flush_final()


@pytest.mark.asyncio
async def test_concurrent_updates_no_race_during_sink_await() -> None:
    """Adversarial finding C: _dirty must be cleared BEFORE await sink, not after."""
    sink = _RecordingSink()
    sink.delay_seconds = 0.05
    emitter = _make_emitter(sink, flush_interval_s=0.02)
    task = asyncio.create_task(emitter._flush_loop())

    async def slow_sender() -> None:
        await asyncio.sleep(0.01)
        await asyncio.sleep(0.04)
        emitter.update(_item("late-arrival", status="completed"))

    sender = asyncio.create_task(slow_sender())
    emitter.update(_item("oracle"))
    try:
        await sender
        await asyncio.sleep(0.15)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await emitter.flush_final()

    delivered_names: set[str] = set()
    for batch in sink.batches:
        for item in batch.items:
            delivered_names.add(item.subagent_name)
    assert "late-arrival" in delivered_names


@pytest.mark.asyncio
async def test_flush_task_cancellation_cleanly_exits() -> None:
    sink = _RecordingSink()
    emitter = _make_emitter(sink, flush_interval_s=0.05)
    task = asyncio.create_task(emitter._flush_loop())
    emitter.update(_item("oracle"))
    await asyncio.sleep(0.0)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    assert task.done()
    assert task.cancelled() or task.exception() is None
