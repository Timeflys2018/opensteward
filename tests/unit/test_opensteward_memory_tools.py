"""三个记忆工具：只在所有者作用域可用，且说实话。

两个易错点都有构造输入：
- 非所有者会话**不能**拿到所有者的记忆，也不能拿到一个会被误读成"没有记忆"的空结果；
- 未纳入作用域的渠道（飞书）**不能**退化成"用它自己的键检索"——那等于替 P1 定语义。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from opensteward.tools.memory import MemoryExplainTool, MemoryGetTool, MemorySearchTool
from zeyi.core.agent.tools.registry import ToolContext
from zeyi.memory_scope import memory_scope_of, resolve_owner
from zeyi.storage.memory.base import MemoryEntry
from zeyi.storage.memory.composite import CompositeMemoryStore
from zeyi.storage.memory.inmemory_l1 import InMemoryL1Index
from zeyi.storage.memory.sqlite import SqliteMemoryBackend

OWNER = resolve_owner(
    web_user_ids=["admin"], configured_web_users=["admin", "bob"], identity="me"
)


def _ctx(session_id: str, workspace: Path) -> ToolContext:
    return ToolContext(workspace_id="me", workspace_path=workspace, session_id=session_id)


def _entry(eid: str, content: str, layer: str = "L2") -> MemoryEntry:
    now = time.time()
    return MemoryEntry(
        id=eid, layer=layer, type="fact", content=content, created_at=now, updated_at=now
    )


@pytest.fixture
def store(tmp_path: Path) -> CompositeMemoryStore:
    base = tmp_path / "memory"
    base.mkdir()
    return CompositeMemoryStore(l1=InMemoryL1Index(), sqlite=SqliteMemoryBackend(base_dir=base))


async def _seed_owner(store: CompositeMemoryStore) -> None:
    key = memory_scope_of("web:admin", owner=OWNER).key
    entry = _entry("e" * 32, "用户喝美式不加糖，偏好简洁回答")
    await store.store(key, entry)
    await store.index_update(key, entry)


def _tools(store: CompositeMemoryStore, owner=OWNER) -> tuple[Any, Any, Any]:
    return (
        MemorySearchTool(store, owner=owner),
        MemoryGetTool(store, owner=owner),
        MemoryExplainTool(store, owner=owner),
    )


class TestToolSurface:
    def test_all_three_have_independently_readable_first_lines(self) -> None:
        for tool in (MemorySearchTool, MemoryGetTool, MemoryExplainTool):
            first = tool.description.split("\n")[0].strip()
            assert first, f"{tool.name} 的描述首行为空"
            assert not any(hint in first for hint in ("见下文", "如下", "见上")), (
                f"{tool.name} 的描述首行依赖上下文"
            )

    def test_names_are_stable(self) -> None:
        assert MemorySearchTool.name == "memory_search"
        assert MemoryGetTool.name == "memory_get"
        assert MemoryExplainTool.name == "memory_explain"

    def test_tools_are_read_class(self) -> None:
        for tool in (MemorySearchTool, MemoryGetTool, MemoryExplainTool):
            assert tool.tool_class == "read"
            assert tool.side_effect is False


class TestOwnerCanUse:
    async def test_search_hits_and_marks_the_layer(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        await _seed_owner(store)
        search, _get, _explain = _tools(store)

        result = await search.execute(
            {"_call_id": "c1", "query": "美式"}, _ctx("web:admin:s:aaa", tmp_path)
        )

        assert not result.is_error
        text = result.content[0].text
        assert "美式" in text
        assert "L2" in text, "检索结果没有标注所在记忆层"

    async def test_search_can_limit_to_a_layer(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        await _seed_owner(store)
        search, _get, _explain = _tools(store)

        result = await search.execute(
            {"_call_id": "c1", "query": "美式", "layer": "L3"},
            _ctx("web:admin", tmp_path),
        )

        assert not result.is_error
        assert "不加糖" not in result.content[0].text, "layer=L3 却返回了 L2 的事实"

    async def test_get_returns_the_full_content(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        await _seed_owner(store)
        _search, get, _explain = _tools(store)

        result = await get.execute(
            {"_call_id": "c1", "entry_id": "e" * 32}, _ctx("web:admin", tmp_path)
        )

        assert not result.is_error
        assert "美式不加糖" in result.content[0].text

    async def test_get_by_short_id_works(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        await _seed_owner(store)
        _search, get, _explain = _tools(store)

        result = await get.execute(
            {"_call_id": "c1", "entry_id": "eeeeeeee"}, _ctx("web:admin", tmp_path)
        )

        assert not result.is_error, result.content[0].text

    async def test_get_missing_id_says_not_found(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        await _seed_owner(store)
        _search, get, _explain = _tools(store)

        result = await get.execute(
            {"_call_id": "c1", "entry_id": "ffffffff"}, _ctx("web:admin", tmp_path)
        )

        assert result.is_error
        assert "未找到" in result.content[0].text or "not found" in result.content[0].text.lower()

    async def test_explain_returns_source_fields_only(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        await _seed_owner(store)
        _search, _get, explain = _tools(store)

        result = await explain.execute(
            {"_call_id": "c1", "entry_id": "e" * 32}, _ctx("web:admin", tmp_path)
        )

        assert not result.is_error
        text = result.content[0].text
        assert "L2" in text
        for phrase in ("被替代", "替代链", "supersede"):
            assert phrase not in text, f"解释工具声称了底层没有的能力：{phrase}"


class TestGuestIsRefused:
    async def test_guest_search_returns_unavailable_not_empty(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        await _seed_owner(store)
        search, _get, _explain = _tools(store)

        result = await search.execute(
            {"_call_id": "c1", "query": "美式"}, _ctx("web:bob:s:bbb", tmp_path)
        )

        text = result.content[0].text
        assert "美式" not in text, "非所有者拿到了所有者的记忆"
        assert "无个人记忆" in text, "空结果会被误读成'没有记忆'"
        # 两档不可用理由必须区分：guest 说的是账号作用域，不是渠道未覆盖。
        assert "非所有者账号" in text, f"guest 没给出账号作用域的理由：{text}"
        assert "该渠道" not in text, f"guest 被误判成渠道未覆盖：{text}"

    async def test_guest_get_is_refused(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        await _seed_owner(store)
        _search, get, _explain = _tools(store)

        result = await get.execute(
            {"_call_id": "c1", "entry_id": "e" * 32}, _ctx("web:bob", tmp_path)
        )

        text = result.content[0].text
        assert "美式" not in text
        assert "无个人记忆" in text
        assert "非所有者账号" in text, f"guest 没给出账号作用域的理由：{text}"
        assert "该渠道" not in text, f"guest 被误判成渠道未覆盖：{text}"


class TestLegacyChannelIsRefused:
    async def test_feishu_search_does_not_fall_back_to_its_own_key(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        legacy_key = memory_scope_of("feishu:cli:app:oc_chat", owner=OWNER).key
        await store.store(legacy_key, _entry("f" * 32, "群里的约定"))
        search, _get, _explain = _tools(store)

        result = await search.execute(
            {"_call_id": "c1", "query": "约定"},
            _ctx("feishu:cli:app:oc_chat", tmp_path),
        )

        text = result.content[0].text
        assert "群里的约定" not in text, (
            "记忆工具在未覆盖渠道里退化成按该渠道自己的键检索了"
        )
        assert "无个人记忆" in text
        assert "该渠道" in text, f"未覆盖渠道没给出渠道层面的理由：{text}"
        assert "非所有者账号" not in text, f"渠道会话被误判成非所有者账号：{text}"

    async def test_feishu_get_is_refused(
        self, store: CompositeMemoryStore, tmp_path: Path
    ) -> None:
        legacy_key = memory_scope_of("feishu:cli:app:oc_chat", owner=OWNER).key
        await store.store(legacy_key, _entry("f" * 32, "群里的约定"))
        _search, get, _explain = _tools(store)

        result = await get.execute(
            {"_call_id": "c1", "entry_id": "f" * 32},
            _ctx("feishu:cli:app:oc_chat", tmp_path),
        )

        text = result.content[0].text
        assert "群里的约定" not in text
        assert "无个人记忆" in text
        assert "该渠道" in text, f"未覆盖渠道没给出渠道层面的理由：{text}"
        assert "非所有者账号" not in text, f"渠道会话被误判成非所有者账号：{text}"


class TestDescriptionsAreHonest:
    def test_explain_description_makes_no_supersede_promise(self) -> None:
        text = MemoryExplainTool.description.lower()
        for promise in ("显示被哪条记忆替代", "返回替代链", "superseded_by", "supersede chain"):
            assert promise not in text

    def test_search_description_mentions_personal_memory(self) -> None:
        assert "记忆" in MemorySearchTool.description
