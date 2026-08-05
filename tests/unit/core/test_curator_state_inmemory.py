"""Tests for InMemoryCuratorStateStore — Redis-free fallback for Curator state."""

from __future__ import annotations

import time

import pytest

from pyclaw.core.curator_state_inmemory import InMemoryCuratorStateStore


@pytest.fixture
def store() -> InMemoryCuratorStateStore:
    return InMemoryCuratorStateStore()


class TestInMemoryCuratorStateStore:
    async def test_get_last_scan_at_returns_none_when_empty(
        self, store: InMemoryCuratorStateStore
    ) -> None:
        result = await store.get_last_scan_at()
        assert result is None

    async def test_get_last_review_at_returns_none_when_empty(
        self, store: InMemoryCuratorStateStore
    ) -> None:
        result = await store.get_last_review_at()
        assert result is None

    async def test_mark_scan_completed_then_get(self, store: InMemoryCuratorStateStore) -> None:
        before = time.time()
        await store.mark_scan_completed()
        after = time.time()

        result = await store.get_last_scan_at()
        assert result is not None
        assert before <= result <= after

    async def test_mark_review_completed_then_get(self, store: InMemoryCuratorStateStore) -> None:
        before = time.time()
        await store.mark_review_fully_completed()
        after = time.time()

        result = await store.get_last_review_at()
        assert result is not None
        # mark_review stores int(time.time()), so result may be slightly
        # less than `before` due to truncation — use int(before) for comparison
        assert int(before) <= result <= int(after) + 1

    async def test_seed_if_missing_sets_timestamp(self, store: InMemoryCuratorStateStore) -> None:
        await store.seed_if_missing()
        result = await store.get_last_scan_at()
        assert result is not None
        first_ts = result

        # Second seed should NOT overwrite
        await store.seed_if_missing()
        result2 = await store.get_last_scan_at()
        assert result2 == first_ts

    async def test_mark_scan_overwrites_seed(self, store: InMemoryCuratorStateStore) -> None:
        await store.seed_if_missing()
        ts1 = await store.get_last_scan_at()

        time.sleep(0.01)
        await store.mark_scan_completed()
        ts2 = await store.get_last_scan_at()

        assert ts2 > ts1

    async def test_separate_instances_not_shared(self) -> None:
        s1 = InMemoryCuratorStateStore()
        s2 = InMemoryCuratorStateStore()
        await s1.mark_scan_completed()

        assert await s1.get_last_scan_at() is not None
        assert await s2.get_last_scan_at() is None
