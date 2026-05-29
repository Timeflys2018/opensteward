"""V1.5 Phase 2 SubagentProgressEmitter — coalesce sub-agent progress updates.

Owned by `_run_subagent_parallel_bucket` for the duration of a fan-out batch.
Sub-agents call ``update(item)`` at tool_call boundaries; a 250ms flush loop
coalesces high-frequency updates into one ``SubagentProgressBatch`` event
per window and pushes it to the channel-supplied sink callback.

The sink bypasses the runner's async generator (Decision 9) — runner is
blocked on ``await execute_tool_calls`` during fan-out and cannot ``yield``
new events. The channel registers the sink in ``ToolContext.extras`` at
runner construction time; the emitter calls it directly.

Race-safety contract (Decision 3): ``_dirty`` is cleared BEFORE awaiting
the sink, never after. A concurrent ``update()`` arriving during the await
re-sets ``_dirty=True`` and is captured on the next tick.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from pyclaw.models.agent import SubagentProgressBatch, SubagentProgressItem

logger = logging.getLogger(__name__)


SubagentProgressSink = Callable[[SubagentProgressBatch], Awaitable[None]]


_DEFAULT_FLUSH_INTERVAL_S = 0.25


class SubagentProgressEmitter:
    def __init__(
        self,
        *,
        progress_batch_id: str,
        sink: SubagentProgressSink | None,
        flush_interval_s: float = _DEFAULT_FLUSH_INTERVAL_S,
    ) -> None:
        self._progress_batch_id = progress_batch_id
        self._sink = sink
        self._flush_interval_s = flush_interval_s
        self._states: dict[str, SubagentProgressItem] = {}
        self._dirty = False
        self._seq = 0
        self._closed = False

    def update(self, item: SubagentProgressItem) -> None:
        if self._closed:
            return
        self._states[item.sub_session_id] = item
        self._dirty = True

    async def _flush_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._flush_interval_s)
                await self._maybe_flush()
        except asyncio.CancelledError:
            return

    async def flush_final(self) -> None:
        await self._maybe_flush(force=True)
        self._closed = True

    async def _maybe_flush(self, *, force: bool = False) -> None:
        if not self._dirty and not force:
            return
        if self._sink is None:
            self._dirty = False
            return
        self._dirty = False
        items_snapshot = list(self._states.values())
        if not items_snapshot and not force:
            return
        self._seq += 1
        batch = SubagentProgressBatch(
            progress_batch_id=self._progress_batch_id,
            batch_seq=self._seq,
            items=items_snapshot,
        )
        try:
            await self._sink(batch)
        except Exception:
            logger.warning("subagent.progress.sink_failed", exc_info=True)


__all__ = ["SubagentProgressEmitter", "SubagentProgressSink"]
