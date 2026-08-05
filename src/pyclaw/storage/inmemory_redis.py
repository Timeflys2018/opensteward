"""InMemoryRedis — Redis-like in-process fallback for single-process mode.

Implements the subset of Redis commands used by WorkingMemoryHook,
UpdateWorkingMemoryTool, SopCandidateTracker, and CuratorStateStore.

All methods are async to match redis.asyncio interface.
Values are stored as str (matching decode_responses=True behavior).
"""

from __future__ import annotations

from typing import Any


class InMemoryRedis:
    """In-process Redis-like client for single-process fallback mode.

    Implements: hgetall, hset, hget, hdel, hlen, rpush, lpop, lrange,
    expire, get, set (with optional nx kwarg).

    Not implemented: eval (used by RedisLockManager — use NoOpLockManager instead),
    pipeline (not needed — components call methods individually).
    """

    def __init__(self) -> None:
        self._strings: dict[str, str] = {}
        self._hashes: dict[str, dict[str, str]] = {}
        self._lists: dict[str, list[str]] = {}

    async def get(self, key: str) -> str | None:
        return self._strings.get(key)

    async def set(self, key: str, value: str, *, nx: bool = False, **kwargs: Any) -> bool | None:
        if nx and key in self._strings:
            return None
        self._strings[key] = value
        return True

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self._hashes.get(key, {}))

    async def hget(self, key: str, field: str) -> str | None:
        h = self._hashes.get(key, {})
        return h.get(field)

    async def hset(self, key: str, field: str = "", value: str = "", *, mapping: dict[str, str] | None = None, **kwargs: Any) -> int:
        h = self._hashes.setdefault(key, {})
        added = 0
        if mapping:
            for k, v in mapping.items():
                if k not in h:
                    added += 1
                h[k] = v
        else:
            if field not in h:
                added += 1
            h[field] = value
        return added

    async def hdel(self, key: str, *fields: str) -> int:
        h = self._hashes.get(key, {})
        removed = 0
        for f in fields:
            if f in h:
                del h[f]
                removed += 1
        return removed

    async def hlen(self, key: str) -> int:
        return len(self._hashes.get(key, {}))

    async def rpush(self, key: str, value: str) -> int:
        lst = self._lists.setdefault(key, [])
        lst.append(value)
        return len(lst)

    async def lpop(self, key: str) -> str | None:
        lst = self._lists.get(key, [])
        if not lst:
            return None
        return lst.pop(0)

    async def lrange(self, key: str, start: int, stop: int) -> list[str]:
        lst = self._lists.get(key, [])
        if not lst:
            return []
        if stop == -1:
            return list(lst[start:])
        return list(lst[start : stop + 1])

    async def expire(self, key: str, ttl: int) -> bool:
        # No-op: in-memory data is process-scoped, TTL not enforced
        return True

    async def ping(self) -> bool:
        return True
