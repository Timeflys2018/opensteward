"""自动事实抽取：只从**用户说过的话**里取，宁少勿滥。

三条底线（都是"不做就会伤害用户"的）：
- 只喂用户消息：助手输出是我们的推测，写进长期记忆会自我强化成"用户事实"。
- 解析失败/空数组就零写入：宁可没记住，也不要记错。
- 写入走 memorize 的同一条路径（同一种 MemoryEntry、同一把 owner 键），否则检索会一半看不见。
"""

from __future__ import annotations

import json

import pytest

from opensteward.memory.extractor import FactExtractor
from zeyi.memory_scope import OwnerSpec
from zeyi.storage.memory.base import MemoryEntry


class FakeLLM:
    def __init__(self, payload: object) -> None:
        self._payload = payload
        self.calls: list[dict] = []

    async def complete(self, *, messages, model=None, system=None, temperature=None):  # noqa: ANN001, ANN202
        self.calls.append(
            {"messages": messages, "system": system, "temperature": temperature, "model": model}
        )

        class Resp:
            text = self._payload if isinstance(self._payload, str) else json.dumps(self._payload)

        return Resp()


class FakeMemory:
    def __init__(self) -> None:
        self.entries: dict[str, list[MemoryEntry]] = {}

    async def index_get(self, session_key: str) -> list[MemoryEntry]:
        return list(self.entries.get(session_key, []))

    async def store(self, session_key: str, entry: MemoryEntry) -> None:
        self.entries.setdefault(session_key, []).append(entry)


OWNER = OwnerSpec(web_user_ids=frozenset({"admin"}), identity="me")


def _extractor(llm: FakeLLM, memory: FakeMemory) -> FactExtractor:
    return FactExtractor(llm=llm, memory_store=memory, owner=OWNER)


async def _run(extractor: FactExtractor, messages: list[str], session_id: str = "web:admin:main"):
    return await extractor.extract(session_id=session_id, user_messages=messages)


class TestOnlyUserMessages:
    @pytest.mark.asyncio
    async def test_prompt_contains_only_user_text(self) -> None:
        llm = FakeLLM([])
        extractor = _extractor(llm, FakeMemory())

        await _run(extractor, ["我住杭州", "周三下午固定开会"])

        prompt = json.dumps(llm.calls[0]["messages"], ensure_ascii=False)
        assert "我住杭州" in prompt
        assert "周三下午固定开会" in prompt
        assert llm.calls[0]["temperature"] == 0, "抽取要确定性，不要发挥"


class TestNoHallucination:
    @pytest.mark.asyncio
    async def test_empty_result_writes_nothing(self) -> None:
        memory = FakeMemory()
        extractor = _extractor(FakeLLM([]), memory)

        stored = await _run(extractor, ["你好", "今天怎么样"])

        assert stored == []
        assert memory.entries == {}

    @pytest.mark.asyncio
    async def test_invalid_json_writes_nothing(self) -> None:
        memory = FakeMemory()
        extractor = _extractor(FakeLLM("这不是 JSON"), memory)

        stored = await _run(extractor, ["我住杭州"])

        assert stored == []
        assert memory.entries == {}

    @pytest.mark.asyncio
    async def test_entries_missing_required_fields_are_dropped(self) -> None:
        memory = FakeMemory()
        extractor = _extractor(
            FakeLLM([{"text": "我住杭州"}, {"text": "", "category": "identity"}, {"category": "goal"}]),
            memory,
        )

        stored = await _run(extractor, ["我住杭州"])

        assert [f.text for f in stored] == ["我住杭州"]


class TestWritesThroughMemorizePath:
    @pytest.mark.asyncio
    async def test_uses_owner_key_and_records_source(self) -> None:
        memory = FakeMemory()
        extractor = _extractor(
            FakeLLM([{"text": "我住杭州", "category": "identity", "confidence": 0.9}]),
            memory,
        )

        await _run(extractor, ["我住杭州"], session_id="web:admin:s:abc")

        entries = memory.entries[OWNER.personal_key]
        assert len(entries) == 1
        assert entries[0].content == "我住杭州"
        assert entries[0].source_session_id == "web:admin:s:abc"
        assert entries[0].layer == "L2"


class TestDedupe:
    @pytest.mark.asyncio
    async def test_near_duplicate_is_skipped(self) -> None:
        memory = FakeMemory()
        await memory.store(
            OWNER.personal_key,
            MemoryEntry(id="e1", layer="L2", type="fact", content="我住杭州", created_at=0, updated_at=0),
        )
        extractor = _extractor(
            FakeLLM([{"text": "我住杭州", "category": "identity", "confidence": 0.9}]), memory
        )

        stored = await _run(extractor, ["我住杭州"])

        assert stored == []
        assert len(memory.entries[OWNER.personal_key]) == 1, "同一条不要记两遍"

    @pytest.mark.asyncio
    async def test_similar_but_distinct_is_kept(self) -> None:
        memory = FakeMemory()
        await memory.store(
            OWNER.personal_key,
            MemoryEntry(id="e1", layer="L2", type="fact", content="我住杭州", created_at=0, updated_at=0),
        )
        extractor = _extractor(
            FakeLLM([{"text": "我喝美式不加糖", "category": "preference", "confidence": 0.9}]), memory
        )

        stored = await _run(extractor, ["我喝美式不加糖"])

        assert len(stored) == 1
        assert len(memory.entries[OWNER.personal_key]) == 2
