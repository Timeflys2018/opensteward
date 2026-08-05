"""InMemorySopCandidateStore — Redis-free fallback for SOP candidate tracking.

Drop-in replacement for the Redis Hash operations used by SopCandidateTracker.
Stores per-session candidate metadata in an in-process dict with FIFO eviction.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class InMemorySopCandidateStore:
    """In-process SOP candidate store — per-session turn metadata.

    Uses dict[str, dict[str, str]] where outer key is session_id,
    inner key is turn_id, inner value is JSON string of candidate metadata.
    """

    def __init__(self, *, max_candidates: int = 100) -> None:
        self._data: dict[str, dict[str, str]] = {}
        self._order: dict[str, list[str]] = {}
        self._max_candidates = max_candidates

    async def get_all(self, session_id: str) -> dict[str, str]:
        return dict(self._data.get(session_id, {}))

    async def set(self, session_id: str, turn_id: str, data: str) -> None:
        store = self._data.setdefault(session_id, {})
        order = self._order.setdefault(session_id, [])

        is_new = turn_id not in store
        store[turn_id] = data

        if is_new:
            order.append(turn_id)
            self._evict_if_needed(session_id)

    async def count(self, session_id: str) -> int:
        return len(self._data.get(session_id, {}))

    async def delete(self, session_id: str, turn_id: str) -> None:
        store = self._data.get(session_id)
        order = self._order.get(session_id)
        if store is not None:
            store.pop(turn_id, None)
        if order is not None:
            try:
                order.remove(turn_id)
            except ValueError:
                pass

    async def evict_oldest(self, session_id: str, batch_size: int = 10) -> None:
        store = self._data.get(session_id)
        order = self._order.get(session_id)
        if not store or not order:
            return

        while len(store) > self._max_candidates and order:
            # Evict a batch
            for _ in range(min(batch_size, len(order))):
                if not order:
                    break
                oldest = order.pop(0)
                store.pop(oldest, None)

    def _evict_if_needed(self, session_id: str) -> None:
        store = self._data.get(session_id)
        order = self._order.get(session_id)
        if not store or not order:
            return

        while len(store) > self._max_candidates and order:
            oldest = order.pop(0)
            store.pop(oldest, None)
