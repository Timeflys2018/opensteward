"""Tests for NoOpLockManager — single-process fallback for distributed lock."""

from __future__ import annotations

import pytest

from pyclaw.storage.lock.noop import NoOpLockManager


@pytest.fixture
def lock() -> NoOpLockManager:
    return NoOpLockManager()


class TestNoOpLockManager:
    async def test_acquire_returns_non_empty_token(self, lock: NoOpLockManager) -> None:
        token = await lock.acquire("some-key")
        assert isinstance(token, str)
        assert len(token) > 0

    async def test_acquire_never_raises(self, lock: NoOpLockManager) -> None:
        # Acquire same key multiple times — should never raise LockAcquireError
        await lock.acquire("key")
        await lock.acquire("key")
        await lock.acquire("key")

    async def test_release_returns_true(self, lock: NoOpLockManager) -> None:
        token = await lock.acquire("key")
        result = await lock.release("key", token)
        assert result is True

    async def test_release_with_any_token_returns_true(self, lock: NoOpLockManager) -> None:
        result = await lock.release("key", "any-random-token")
        assert result is True

    async def test_renew_returns_true(self, lock: NoOpLockManager) -> None:
        token = await lock.acquire("key")
        result = await lock.renew("key", token, 5000)
        assert result is True

    async def test_acquire_with_custom_ttl(self, lock: NoOpLockManager) -> None:
        token = await lock.acquire("key", ttl_ms=10000)
        assert len(token) > 0

    async def test_acquire_returns_different_tokens(self, lock: NoOpLockManager) -> None:
        t1 = await lock.acquire("key")
        t2 = await lock.acquire("key")
        assert t1 != t2  # Each call generates a new random token
