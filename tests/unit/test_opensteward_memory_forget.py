"""`memory_forget`：让"别记这个"真的生效。

真机发现：引擎的 `forget` 只查 `procedures` 表，而自动抽取的用户事实在 `facts` 表——
唯一的删除工具**够不到用户事实**，"可撤销"于是变成空话。这个工具补的就是这一刀。

三条底线：按内容能删、命中多条不许猜、没命中要说没找到（而不是假装删了）。
"""

from __future__ import annotations

import pytest

from opensteward.tools.memory import MemoryForgetTool
from zeyi.memory_scope import OwnerSpec
from zeyi.storage.memory.base import MemoryEntry

OWNER = OwnerSpec(web_user_ids=frozenset({"admin"}), identity="me")
KEY = OWNER.personal_key


def _entry(eid: str, content: str) -> MemoryEntry:
    return MemoryEntry(
        id=eid, layer="L2", type="fact", content=content, created_at=0, updated_at=0
    )


class FakeStore:
    def __init__(self, entries: list[MemoryEntry]) -> None:
        self.entries = list(entries)
        self.deleted: list[str] = []

    async def index_get(self, key: str) -> list[MemoryEntry]:  # noqa: ARG002
        return list(self.entries)

    async def search(self, key: str, query: str, *, layers=None, limit=5):  # noqa: ARG002
        return [e for e in self.entries if query in e.content][:limit]

    async def delete(self, key: str, entry_id: str) -> None:  # noqa: ARG002
        self.deleted.append(entry_id)
        self.entries = [e for e in self.entries if e.id != entry_id]


class Ctx:
    user_id = "admin"
    session_id = "web:admin:main"


async def _call(store: FakeStore, **args) -> str:
    tool = MemoryForgetTool(store, owner=OWNER)
    result = await tool.execute({"_call_id": "c1", **args}, Ctx())
    return result.content[0].text


class TestForgetByText:
    @pytest.mark.asyncio
    async def test_deletes_the_single_match(self) -> None:
        store = FakeStore([_entry("a" * 32, "用户住在杭州。")])

        out = await _call(store, query="杭州")

        assert "已删除" in out
        assert store.deleted == ["a" * 32]
        assert store.entries == []

    @pytest.mark.asyncio
    async def test_multiple_matches_are_listed_not_guessed(self) -> None:
        store = FakeStore(
            [_entry("a" * 32, "用户住在杭州。"), _entry("b" * 32, "杭州周三下午开会。")]
        )

        out = await _call(store, query="杭州")

        assert "2 条" in out
        assert store.deleted == [], "命中多条时不许替用户猜"
        assert ("a" * 8) in out and ("b" * 8) in out

    @pytest.mark.asyncio
    async def test_miss_is_explicit(self) -> None:
        store = FakeStore([_entry("a" * 32, "用户住在杭州。")])

        out = await _call(store, query="上海")

        assert "没有找到" in out
        assert store.deleted == []


class TestForgetById:
    @pytest.mark.asyncio
    async def test_short_id_works(self) -> None:
        store = FakeStore([_entry("abcdef1234567890", "用户住在杭州。")])

        out = await _call(store, entry_id="abcdef12")

        assert "已删除" in out
        assert store.deleted == ["abcdef1234567890"]

    @pytest.mark.asyncio
    async def test_unknown_id_says_so(self) -> None:
        store = FakeStore([_entry("a" * 32, "用户住在杭州。")])

        out = await _call(store, entry_id="zzzz")

        assert "没有找到" in out
        assert store.deleted == []


class TestGuard:
    @pytest.mark.asyncio
    async def test_requires_a_target(self) -> None:
        store = FakeStore([])

        out = await _call(store)

        assert "需要" in out

    @pytest.mark.asyncio
    async def test_is_marked_as_side_effect(self) -> None:
        assert MemoryForgetTool(FakeStore([]), owner=OWNER).side_effect is True


class _FakeBackend:
    """真机上的形状：事实在 facts 表里，`index_get` 看不到。"""

    def __init__(self) -> None:
        import sqlite3

        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        self._conn.execute("CREATE TABLE facts (id TEXT PRIMARY KEY, content TEXT)")

    async def _get_conn(self, key: str):  # noqa: ARG002
        return self._conn


class IndexBlindStore(FakeStore):
    def __init__(self, entries: list[MemoryEntry]) -> None:
        super().__init__(entries)
        self._sqlite = _FakeBackend()
        for entry in entries:
            self._sqlite._conn.execute(
                "INSERT INTO facts (id, content) VALUES (?, ?)", (entry.id, entry.content)
            )

    async def index_get(self, key: str) -> list[MemoryEntry]:  # noqa: ARG002
        return []


class TestFindFallsBackToSearch:
    @pytest.mark.asyncio
    async def test_id_resolution_works_when_index_is_blind(self) -> None:
        store = IndexBlindStore([_entry("3cd13f690f8a44f692cd602342a50cfe", "用户住在杭州。")])

        out = await _call(store, entry_id="3cd13f69")

        assert "已删除" in out, "拿到正确 ID 却删不掉，等于'可撤销'是空话"
        assert store.deleted == ["3cd13f690f8a44f692cd602342a50cfe"]
