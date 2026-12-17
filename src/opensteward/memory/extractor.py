"""自动事实抽取：把用户说过的话变成长期记忆。

三条底线：

- **只从用户消息里取**：助手输出是我们的推测，写进长期记忆会形成自我强化——下次检索到它，
  又被当成用户事实强化一遍。
- **宁少勿滥**：解析失败、空数组、字段不全，一律不写。记错比没记住更糟。
- **走 memorize 的同一条路径**：同一个 `MemoryEntry`、同一把 `owner.personal_key`。
  另建一套存储会让检索"一半看不见"。
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from zeyi.memory_scope import OwnerSpec
from zeyi.storage.memory.base import MemoryEntry, MemoryStore

logger = logging.getLogger(__name__)

CATEGORIES = ("identity", "preference", "schedule", "goal")
DEDUPE_THRESHOLD = 0.8
MAX_MESSAGES = 20

_SYSTEM = (
    "你是一个严格的事实抽取器。只输出 JSON 数组，不要任何解释文字。"
    "数组元素形如 {\"text\": ..., \"category\": ..., \"confidence\": 0-1}。"
)

_PROMPT = """从下面这些**用户本人说过的话**里，抽出关于这个用户的稳定事实。

只抽四类：
- identity：身份与归属（住哪、做什么工作、家庭成员）
- preference：长期偏好与明确边界（口味、习惯、不想要什么）
- schedule：固定的时间安排（每周几做什么）
- goal：长期目标（想达成什么）

不要抽：一次性指令、寒暄、对当前网页/文件的描述、临时的情绪。
没有符合的事实就返回空数组 []，不要为了凑数编造。

用户说过的话：
{messages}
"""


@dataclass(frozen=True)
class Fact:
    text: str
    category: str
    confidence: float


class FactExtractor:
    def __init__(
        self,
        *,
        llm: Any,
        memory_store: MemoryStore,
        owner: OwnerSpec,
        model: str | None = None,
        dedupe_threshold: float = DEDUPE_THRESHOLD,
    ) -> None:
        self._llm = llm
        self._memory = memory_store
        self._owner = owner
        self._model = model
        self._threshold = dedupe_threshold

    async def extract(self, *, session_id: str, user_messages: list[str]) -> list[Fact]:
        messages = [m.strip() for m in user_messages if m and m.strip()]
        if not messages:
            return []

        facts = await self._ask_llm(messages[-MAX_MESSAGES:])
        if not facts:
            return []

        existing = await self._memory.index_get(self._owner.personal_key)
        known = [entry.content for entry in existing]

        stored: list[Fact] = []
        for fact in facts:
            if any(_similar(fact.text, prior) >= self._threshold for prior in known):
                continue
            entry = MemoryEntry(
                id=str(uuid.uuid4()),
                layer="L2",
                type="fact",
                content=fact.text,
                source_session_id=session_id,
                created_at=time.time(),
                updated_at=time.time(),
            )
            await self._memory.store(self._owner.personal_key, entry)
            known.append(fact.text)
            stored.append(fact)
        return stored

    async def _ask_llm(self, messages: list[str]) -> list[Fact]:
        prompt = _PROMPT.format(messages="\n".join(f"- {m}" for m in messages))
        try:
            response = await self._llm.complete(
                messages=[{"role": "user", "content": prompt}],
                system=_SYSTEM,
                model=self._model,
                temperature=0,
            )
        except Exception:  # noqa: BLE001 - 抽取失败不能影响主对话
            logger.warning("事实抽取的模型调用失败", exc_info=True)
            return []
        return _parse_facts(getattr(response, "text", ""))


def _parse_facts(raw: str) -> list[Fact]:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[-1] if "\n" in text else text
    try:
        parsed = json.loads(text)
    except ValueError:
        logger.info("事实抽取返回的不是 JSON，按没有新事实处理")
        return []
    if not isinstance(parsed, list):
        return []

    facts: list[Fact] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        content = str(item.get("text") or "").strip()
        if not content:
            continue
        category = str(item.get("category") or "identity").strip().lower()
        if category not in CATEGORIES:
            category = "identity"
        try:
            confidence = float(item.get("confidence", 0.8))
        except (TypeError, ValueError):
            confidence = 0.8
        facts.append(Fact(text=content, category=category, confidence=confidence))
    return facts


def _similar(a: str, b: str) -> float:
    """字符二元组 Jaccard。中文没有空格分词的可靠默认值，字符级够用且可解释。"""
    left = _bigrams(a)
    right = _bigrams(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _bigrams(text: str) -> set[str]:
    cleaned = "".join(text.split())
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)} or {cleaned}
