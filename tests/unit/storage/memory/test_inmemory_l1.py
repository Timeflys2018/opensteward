"""Tests for InMemoryL1Index — the Redis-free fallback for L1 memory index.

TDD RED phase: these tests are written BEFORE the implementation.
Run them first to confirm they fail (RED), then implement InMemoryL1Index (GREEN).
"""

from __future__ import annotations

import time

import pytest

from unione.storage.memory.base import MemoryEntry
from unione.storage.memory.inmemory_l1 import InMemoryL1Index


@pytest.fixture
def l1() -> InMemoryL1Index:
    return InMemoryL1Index(max_entries=5, max_chars=200)


def _make_entry(entry_id: str, content: str, updated_at: float) -> MemoryEntry:
    return MemoryEntry(
        id=entry_id,
        layer="L1",
        type="fact",
        content=content,
        source_session_id="s1",
        created_at=updated_at,
        updated_at=updated_at,
    )


class TestInMemoryL1Index:
    async def test_index_get_returns_empty_for_unknown_session(self, l1: InMemoryL1Index) -> None:
        result = await l1.index_get("unknown-session")
        assert result == []

    async def test_index_get_returns_entries_sorted_by_updated_at_descending(
        self, l1: InMemoryL1Index
    ) -> None:
        t0 = time.time()
        await l1.index_update("sk", _make_entry("e1", "old", t0))
        await l1.index_update("sk", _make_entry("e2", "new", t0 + 10))

        result = await l1.index_get("sk")
        assert len(result) == 2
        assert result[0].id == "e2"  # most recent first
        assert result[1].id == "e1"

    async def test_index_update_overwrites_existing_entry(self, l1: InMemoryL1Index) -> None:
        t0 = time.time()
        await l1.index_update("sk", _make_entry("e1", "original", t0))
        await l1.index_update("sk", _make_entry("e1", "updated", t0 + 5))

        result = await l1.index_get("sk")
        assert len(result) == 1
        assert result[0].content == "updated"

    async def test_index_remove_deletes_entry(self, l1: InMemoryL1Index) -> None:
        await l1.index_update("sk", _make_entry("e1", "content", time.time()))
        await l1.index_remove("sk", "e1")

        result = await l1.index_get("sk")
        assert result == []

    async def test_index_remove_nonexistent_is_noop(self, l1: InMemoryL1Index) -> None:
        # Should not raise
        await l1.index_remove("sk", "nonexistent")

    async def test_eviction_by_max_entries(self) -> None:
        l1 = InMemoryL1Index(max_entries=3, max_chars=10000)
        t0 = time.time()
        for i in range(5):
            await l1.index_update("sk", _make_entry(f"e{i}", f"content{i}", t0 + i))

        result = await l1.index_get("sk")
        assert len(result) == 3
        # Oldest 2 (e0, e1) evicted, e2/e3/e4 remain
        ids = {e.id for e in result}
        assert ids == {"e2", "e3", "e4"}

    async def test_eviction_by_max_chars(self) -> None:
        l1 = InMemoryL1Index(max_entries=100, max_chars=50)
        t0 = time.time()
        # Each entry has ~20 chars content, so 3 entries = ~60 chars > 50
        for i in range(3):
            await l1.index_update("sk", _make_entry(f"e{i}", "x" * 20, t0 + i))

        result = await l1.index_get("sk")
        # Should have evicted oldest entries to get under 50 chars
        total_chars = sum(len(e.content) for e in result)
        assert total_chars <= 50

    async def test_separate_instances_not_shared(self) -> None:
        l1a = InMemoryL1Index()
        l1b = InMemoryL1Index()
        await l1a.index_update("sk", _make_entry("e1", "content", time.time()))

        result_b = await l1b.index_get("sk")
        assert result_b == []

    async def test_different_session_keys_isolated(self, l1: InMemoryL1Index) -> None:
        await l1.index_update("sk1", _make_entry("e1", "content1", time.time()))
        await l1.index_update("sk2", _make_entry("e2", "content2", time.time()))

        result1 = await l1.index_get("sk1")
        result2 = await l1.index_get("sk2")
        assert len(result1) == 1
        assert result1[0].id == "e1"
        assert len(result2) == 1
        assert result2[0].id == "e2"

    async def test_close_is_noop(self, l1: InMemoryL1Index) -> None:
        # Should not raise
        await l1.close()

    async def test_count_by_layer_uses_l1(self, l1: InMemoryL1Index) -> None:
        """CompositeMemoryStore.count_by_layer calls l1.index_get for L1 count."""
        await l1.index_update("sk", _make_entry("e1", "content", time.time()))
        await l1.index_update("sk", _make_entry("e2", "content", time.time()))

        entries = await l1.index_get("sk")
        assert len(entries) == 2  # This is what count_by_layer uses
