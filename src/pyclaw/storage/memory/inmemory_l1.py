"""InMemoryL1Index — Redis-free fallback for L1 memory index.

Drop-in replacement for RedisL1Index using in-process Python dict.
Same interface: index_get, index_update, index_remove, close, _evict.

Trade-off: state is process-scoped (not shared across workers, lost on restart).
This is acceptable for single-process dev mode — L2/L3/L4 SQLite data survives.
"""

from __future__ import annotations

from pyclaw.storage.memory.base import MemoryEntry


class InMemoryL1Index:
    """In-process L1 hot memory index — Redis-free fallback.

    Uses dict[str, dict[str, str]] where outer key is session_key,
    inner key is entry_id, inner value is the MemoryEntry JSON string.
    """

    def __init__(
        self,
        *,
        max_entries: int = 30,
        max_chars: int = 3000,
    ) -> None:
        self._data: dict[str, dict[str, str]] = {}
        self._max_entries = max_entries
        self._max_chars = max_chars

    async def index_get(self, session_key: str) -> list[MemoryEntry]:
        store = self._data.get(session_key)
        if not store:
            return []
        entries = [MemoryEntry.model_validate_json(v) for v in store.values()]
        entries.sort(key=lambda e: e.updated_at, reverse=True)
        return entries

    async def index_update(self, session_key: str, entry: MemoryEntry) -> None:
        store = self._data.setdefault(session_key, {})
        store[entry.id] = entry.model_dump_json()
        self._evict(session_key)

    async def index_remove(self, session_key: str, entry_id: str) -> None:
        store = self._data.get(session_key)
        if store is not None:
            store.pop(entry_id, None)

    async def close(self) -> None:
        pass

    def _evict(self, session_key: str) -> None:
        store = self._data.get(session_key)
        if not store:
            return

        entries = [
            (field, MemoryEntry.model_validate_json(value))
            for field, value in store.items()
        ]
        entries.sort(key=lambda pair: pair[1].updated_at)

        # Evict by count
        while len(entries) > self._max_entries:
            field, _ = entries.pop(0)
            store.pop(field, None)

        # Evict by total chars
        total = sum(len(pair[1].content) for pair in entries)
        while total > self._max_chars and entries:
            field, removed = entries.pop(0)
            store.pop(field, None)
            total -= len(removed.content)
