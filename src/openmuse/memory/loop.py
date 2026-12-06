"""主动记忆的后台循环。

与 P2 的调度循环同构：睡一会儿、扫一轮、可被唤醒、关停随 TaskManager 一起取消。
区别是它不做固定高频轮询——默认 5 分钟一次，且**开关关闭时连会话都不读**，
因为"关掉之后还在偷偷读你的对话"比不记更糟。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from zeyi.memory_scope import OwnerSpec

logger = logging.getLogger(__name__)

DEFAULT_INTERVAL_SECONDS = 300.0
SESSIONS_PER_USER = 20


class ProactiveLoop:
    def __init__(
        self,
        *,
        store: Any,
        sessions: Any,
        extractor: Any,
        owner: OwnerSpec,
        enabled: bool = True,
        interval_s: float = DEFAULT_INTERVAL_SECONDS,
    ) -> None:
        self._store = store
        self._sessions = sessions
        self._extractor = extractor
        self._owner = owner
        self._enabled = enabled
        self._interval = interval_s
        self._wake = asyncio.Event()
        self._busy = asyncio.Lock()

    def wake(self) -> None:
        self._wake.set()

    async def tick(self) -> list[str]:
        if not self._enabled:
            return []
        async with self._busy:
            processed: list[str] = []
            for user_id in sorted(self._owner.web_user_ids):
                try:
                    summaries = await self._sessions.list_session_history(
                        f"web:{user_id}", limit=SESSIONS_PER_USER
                    )
                except Exception:  # noqa: BLE001 - 读不到会话不该让循环退出
                    logger.warning("主动记忆：读取会话列表失败 user=%s", user_id, exc_info=True)
                    continue
                for summary in summaries:
                    session_id = str(getattr(summary, "session_id", ""))
                    if not session_id:
                        continue
                    try:
                        outcome = await self._extractor.run_once(session_id)
                    except Exception:  # noqa: BLE001
                        logger.warning("主动记忆：会话抽取失败 id=%s", session_id, exc_info=True)
                        continue
                    if not getattr(outcome, "skipped", False):
                        processed.append(session_id)
            return processed

    async def run_forever(self) -> None:
        logger.info("主动记忆巡检已启动（间隔 %.0fs，开关=%s）", self._interval, self._enabled)
        try:
            while True:
                self._wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), timeout=self._interval)
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001 - 单轮失败不能让循环死掉
                    logger.warning("主动记忆：本轮巡检失败", exc_info=True)
        except asyncio.CancelledError:
            logger.info("主动记忆巡检已停止")
            raise
