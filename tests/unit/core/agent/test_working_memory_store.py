"""Tests for InMemoryWorkingMemoryStore — Redis-free fallback for Working Memory."""

from __future__ import annotations

import pytest

from pyclaw.core.agent.working_memory import InMemoryWorkingMemoryStore


@pytest.fixture
def wm() -> InMemoryWorkingMemoryStore:
    return InMemoryWorkingMemoryStore(max_chars=100)


class TestInMemoryWorkingMemoryStore:
    async def test_get_all_returns_empty_for_unknown_session(self, wm: InMemoryWorkingMemoryStore) -> None:
        result = await wm.get_all("s1")
        assert result == {}

    async def test_set_then_get_all(self, wm: InMemoryWorkingMemoryStore) -> None:
        await wm.set("s1", "goal", "deploy v2")
        result = await wm.get_all("s1")
        assert result == {"goal": "deploy v2"}

    async def test_set_overwrites_existing_key(self, wm: InMemoryWorkingMemoryStore) -> None:
        await wm.set("s1", "key", "value1")
        await wm.set("s1", "key", "value2")
        result = await wm.get_all("s1")
        assert result == {"key": "value2"}

    async def test_get_order_returns_insertion_order(self, wm: InMemoryWorkingMemoryStore) -> None:
        await wm.set("s1", "a", "1")
        await wm.set("s1", "b", "2")
        await wm.set("s1", "c", "3")
        order = await wm.get_order("s1")
        assert order == ["a", "b", "c"]

    async def test_get_order_does_not_duplicate_on_overwrite(self, wm: InMemoryWorkingMemoryStore) -> None:
        await wm.set("s1", "a", "1")
        await wm.set("s1", "b", "2")
        await wm.set("s1", "a", "updated")  # overwrite
        order = await wm.get_order("s1")
        assert order == ["a", "b"]

    async def test_evict_oldest_removes_first_inserted(self, wm: InMemoryWorkingMemoryStore) -> None:
        await wm.set("s1", "a", "1")
        await wm.set("s1", "b", "2")
        await wm.evict_oldest("s1")

        result = await wm.get_all("s1")
        assert "a" not in result
        assert result == {"b": "2"}

        order = await wm.get_order("s1")
        assert order == ["b"]

    async def test_evict_oldest_empty_session_is_noop(self, wm: InMemoryWorkingMemoryStore) -> None:
        await wm.evict_oldest("unknown")  # should not raise

    async def test_different_sessions_isolated(self, wm: InMemoryWorkingMemoryStore) -> None:
        await wm.set("s1", "key", "val1")
        await wm.set("s2", "key", "val2")

        r1 = await wm.get_all("s1")
        r2 = await wm.get_all("s2")
        assert r1 == {"key": "val1"}
        assert r2 == {"key": "val2"}

    async def test_total_chars_eviction_on_evict_oldest(self) -> None:
        wm = InMemoryWorkingMemoryStore(max_chars=10)
        await wm.set("s1", "a", "12345")  # 5 chars + key "a" = 6
        await wm.set("s1", "b", "12345")  # 5 chars + key "b" = 6, total 12 > 10

        # evict_oldest should remove "a" to bring total under max_chars
        await wm.evict_oldest("s1")
        result = await wm.get_all("s1")
        assert "a" not in result
