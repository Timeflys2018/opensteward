"""主动记忆的后台巡检：找"新消息 → 抽取 → 推进水位"。

只喂用户消息是刻意的：助手输出是我们的推测，写进长期记忆会自我强化。
水位按会话记录，只前进不后退——倒退会让同一段对话被反复抽取，既重复记忆又白烧 token。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from zeyi.models.session import MessageEntry, SessionTree

logger = logging.getLogger(__name__)


def new_user_messages(
    tree: SessionTree, *, after: str | None
) -> tuple[list[str], str]:
    """返回（水位之后的新用户消息，最新条目 id）。

    `after` 为 None 表示从头看。没有新消息时原样返回 `after`，不推进水位。
    """
    start = 0
    if after is not None and after in tree.order:
        start = tree.order.index(after) + 1
    elif after is not None:
        # 水位指向的条目已经不在（比如被压缩掉了）：保守从头看，但只取用户消息。
        start = 0

    messages: list[str] = []
    latest = after or ""
    for entry_id in tree.order[start:]:
        entry = tree.entries.get(entry_id)
        if entry is None:
            continue
        latest = entry_id
        if not isinstance(entry, MessageEntry) or entry.role != "user":
            continue
        text = entry.content if isinstance(entry.content, str) else ""
        if text.strip():
            messages.append(text.strip())
    return messages, latest


@dataclass
class ExtractionOutcome:
    session_id: str
    facts: list[str]
    skipped: bool


class ProactiveExtractor:
    """一轮巡检：从会话里取新用户消息，交给抽取器，推进水位。

    与 `FactExtractor` 分开：前者管"从哪里取、取到哪"，后者只管"怎么抽、怎么存"。
    """

    def __init__(
        self,
        *,
        store: Any,
        sessions: Any,
        extractor: Any,
        enabled: bool = True,
        min_messages: int = 1,
    ) -> None:
        self._store = store
        self._sessions = sessions
        self._extractor = extractor
        self._enabled = enabled
        self._min_messages = min_messages

    async def run_once(self, session_id: str) -> ExtractionOutcome:
        if not self._enabled:
            # 关闭时连会话都不读，更不调模型。
            return ExtractionOutcome(session_id=session_id, facts=[], skipped=True)

        tree = await self._sessions.load(session_id)
        if tree is None:
            return ExtractionOutcome(session_id=session_id, facts=[], skipped=True)

        watermark = self._store.proactive_watermark(session_id)
        messages, latest = new_user_messages(tree, after=watermark)
        if len(messages) < self._min_messages:
            return ExtractionOutcome(session_id=session_id, facts=[], skipped=True)

        facts = await self._extractor.extract(session_id=session_id, user_messages=messages)
        if latest:
            index = tree.order.index(latest) if latest in tree.order else None
            self._store.set_proactive_watermark(session_id, latest, index=index)
        return ExtractionOutcome(
            session_id=session_id, facts=[fact.text for fact in facts], skipped=False
        )
