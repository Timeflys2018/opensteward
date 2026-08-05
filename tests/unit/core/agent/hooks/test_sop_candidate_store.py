"""Tests for InMemorySopCandidateStore — Redis-free fallback for SOP candidate tracking."""

from __future__ import annotations

import json

import pytest

from pyclaw.core.agent.hooks.sop_candidate_store import InMemorySopCandidateStore


@pytest.fixture
def store() -> InMemorySopCandidateStore:
    return InMemorySopCandidateStore(max_candidates=5)


def _make_candidate(turn_id: str, tool: str = "bash") -> str:
    return json.dumps({"turn_id": turn_id, "tool_calls": [{"name": tool}], "timestamp": 1000.0})


class TestInMemorySopCandidateStore:
    async def test_get_all_returns_empty_for_unknown_session(
        self, store: InMemorySopCandidateStore
    ) -> None:
        result = await store.get_all("s1")
        assert result == {}

    async def test_set_then_get_all(self, store: InMemorySopCandidateStore) -> None:
        data = _make_candidate("t1")
        await store.set("s1", "t1", data)
        result = await store.get_all("s1")
        assert result == {"t1": data}

    async def test_count(self, store: InMemorySopCandidateStore) -> None:
        await store.set("s1", "t1", _make_candidate("t1"))
        await store.set("s1", "t2", _make_candidate("t2"))
        count = await store.count("s1")
        assert count == 2

    async def test_count_empty_session(self, store: InMemorySopCandidateStore) -> None:
        count = await store.count("unknown")
        assert count == 0

    async def test_delete_removes_entry(self, store: InMemorySopCandidateStore) -> None:
        await store.set("s1", "t1", _make_candidate("t1"))
        await store.delete("s1", "t1")
        result = await store.get_all("s1")
        assert result == {}

    async def test_delete_nonexistent_is_noop(self, store: InMemorySopCandidateStore) -> None:
        await store.delete("s1", "nonexistent")  # should not raise

    async def test_evict_oldest_removes_oldest_batch(self) -> None:
        store = InMemorySopCandidateStore(max_candidates=3)
        await store.set("s1", "t1", _make_candidate("t1"))
        await store.set("s1", "t2", _make_candidate("t2"))
        await store.set("s1", "t3", _make_candidate("t3"))
        await store.set("s1", "t4", _make_candidate("t4"))  # over cap

        # Should evict oldest (t1), maybe t2 depending on batch size
        result = await store.get_all("s1")
        assert "t4" in result  # newest kept
        assert len(result) <= 3

    async def test_different_sessions_isolated(self, store: InMemorySopCandidateStore) -> None:
        await store.set("s1", "t1", _make_candidate("t1"))
        await store.set("s2", "t1", _make_candidate("t1"))

        r1 = await store.get_all("s1")
        r2 = await store.get_all("s2")
        assert len(r1) == 1
        assert len(r2) == 1

    async def test_set_overwrites_existing_turn(self, store: InMemorySopCandidateStore) -> None:
        await store.set("s1", "t1", _make_candidate("t1", "bash"))
        await store.set("s1", "t1", _make_candidate("t1", "read"))
        result = await store.get_all("s1")
        assert len(result) == 1
        parsed = json.loads(result["t1"])
        assert parsed["tool_calls"][0]["name"] == "read"
