"""InMemoryCuratorStateStore — Redis-free fallback for Curator state.

Drop-in replacement for CuratorStateStore using in-process dict.
Same interface: mark_scan_completed, mark_review_fully_completed,
seed_if_missing, get_last_scan_at, get_last_review_at.
"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)


class InMemoryCuratorStateStore:
    """In-process Curator state — stores 2 timestamps in a dict.

    Trade-off: state lost on process restart. Acceptable for single-process
    dev mode — Curator re-seeds on next startup.
    """

    _SCAN_KEY = "last_run_at"
    _REVIEW_KEY = "llm_review_last_run_at"

    def __init__(self) -> None:
        self._data: dict[str, float] = {}

    async def mark_scan_completed(self) -> None:
        self._data[self._SCAN_KEY] = time.time()

    async def mark_review_fully_completed(self) -> None:
        self._data[self._REVIEW_KEY] = float(int(time.time()))

    async def seed_if_missing(self) -> None:
        if self._SCAN_KEY not in self._data:
            self._data[self._SCAN_KEY] = time.time()

    async def get_last_scan_at(self) -> float | None:
        return self._data.get(self._SCAN_KEY)

    async def get_last_review_at(self) -> int | None:
        val = self._data.get(self._REVIEW_KEY)
        if val is None:
            return None
        return int(val)
