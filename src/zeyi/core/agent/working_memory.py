"""InMemoryWorkingMemoryStore — Redis-free fallback for Working Memory.

Drop-in replacement for the Redis Hash+List operations used by
WorkingMemoryHook and UpdateWorkingMemoryTool.

Interface: get_all, get_order, set, evict_oldest.
"""

from __future__ import annotations


class InMemoryWorkingMemoryStore:
    """In-process Working Memory — per-session key/value store with FIFO ordering.

    Uses dict[str, dict[str, str]] for hash (session_id → {key: value})
    and dict[str, list[str]] for order (session_id → [key, key, ...]).
    """

    def __init__(self, *, max_chars: int = 1024) -> None:
        self._hash: dict[str, dict[str, str]] = {}
        self._order: dict[str, list[str]] = {}
        self._max_chars = max_chars

    async def get_all(self, session_id: str) -> dict[str, str]:
        return dict(self._hash.get(session_id, {}))

    async def get_order(self, session_id: str) -> list[str]:
        return list(self._order.get(session_id, []))

    async def set(self, session_id: str, key: str, value: str) -> None:
        store = self._hash.setdefault(session_id, {})
        order = self._order.setdefault(session_id, [])

        is_new = key not in store
        store[key] = value

        if is_new:
            order.append(key)

    async def evict_oldest(self, session_id: str) -> None:
        store = self._hash.get(session_id)
        order = self._order.get(session_id)
        if not store or not order:
            return

        oldest_key = order.pop(0)
        store.pop(oldest_key, None)
