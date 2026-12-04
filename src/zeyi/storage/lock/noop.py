"""NoOpLockManager — single-process fallback for distributed lock.

When redis_client is None, no concurrent Curator contention is possible
(single process). This lock always succeeds — it exists only to satisfy
the LockManager protocol without requiring Redis.

Trade-off: provides ZERO cross-process safety. Do NOT use in multi-worker
deployments without Redis.
"""

from __future__ import annotations

import secrets


class NoOpLockManager:
    """No-op lock — always succeeds, never blocks.

    Use ONLY in single-process mode (redis_client is None).
    """

    async def acquire(self, key: str, ttl_ms: int = 30_000) -> str:
        return secrets.token_hex(16)

    async def release(self, key: str, token: str) -> bool:
        return True

    async def renew(self, key: str, token: str, ttl_ms: int = 30_000) -> bool:
        return True
