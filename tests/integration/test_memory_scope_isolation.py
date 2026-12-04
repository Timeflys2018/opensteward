"""记忆作用域在真实存储上的行为。

**不 mock 存储**：用真实的 `SqliteMemoryBackend`（经 `CompositeMemoryStore` 组合，
`forget` 要通过它拿 sqlite 连接）落到 tmp_path。断言的是"写进去之后另一条会话能不能
检索到"——mock 掉存储只能证明我们调用了一个"我们以为正确"的函数。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zeyi.core.agent.tools.forget import ForgetTool
from zeyi.core.agent.tools.memorize import MemorizeTool
from zeyi.core.agent.tools.registry import ToolContext
from zeyi.core.commands.context import CommandContext
from zeyi.core.commands.memory import cmd_memory
from zeyi.core.context_engine import DefaultContextEngine
from zeyi.infra.settings import Settings
from zeyi.memory_scope import memory_scope_of, resolve_owner
from zeyi.models import MessageEntry, now_iso
from zeyi.storage.memory.composite import CompositeMemoryStore
from zeyi.storage.memory.inmemory_l1 import InMemoryL1Index
from zeyi.storage.memory.inspection import list_for_user
from zeyi.storage.memory.sqlite import SqliteMemoryBackend
from zeyi.storage.session.base import InMemorySessionStore

OWNER = resolve_owner(
    web_user_ids=["admin"], configured_web_users=["admin", "bob"], identity="me"
)


async def _session_with_tool_use(session_store: InMemorySessionStore, session_key: str) -> str:
    tree = await session_store.create_new_session(session_key, "me", "default")
    sid = tree.header.id
    await session_store.append_entry(
        sid,
        MessageEntry(id="u1", parent_id=None, timestamp=now_iso(), role="user", content="做事"),
        leaf_id="u1",
    )
    await session_store.append_entry(
        sid,
        MessageEntry(
            id="a1",
            parent_id="u1",
            timestamp=now_iso(),
            role="assistant",
            content="调用工具",
            tool_calls=[{"id": "tc1", "function": {"name": "bash", "arguments": "{}"}}],
        ),
        leaf_id="a1",
    )
    await session_store.append_entry(
        sid,
        MessageEntry(
            id="t1",
            parent_id="a1",
            timestamp=now_iso(),
            role="tool",
            content="ok",
            tool_call_id="tc1",
        ),
        leaf_id="t1",
    )
    return sid


def _ctx(session_id: str, workspace: Path) -> ToolContext:
    return ToolContext(workspace_id="me", workspace_path=workspace, session_id=session_id)


def _text(result: Any) -> str:
    return result.system_prompt_addition or ""


@pytest.fixture
def store(tmp_path: Path) -> CompositeMemoryStore:
    base = tmp_path / "memory"
    base.mkdir()
    return CompositeMemoryStore(l1=InMemoryL1Index(), sqlite=SqliteMemoryBackend(base_dir=base))


@pytest.fixture
def session_store() -> InMemorySessionStore:
    return InMemorySessionStore()


def _engine(store: CompositeMemoryStore) -> DefaultContextEngine:
    return DefaultContextEngine(
        memory_store=store, memory_settings=Settings().memory, owner=OWNER
    )


class TestCrossSessionRecall:
    async def test_owner_new_session_recalls_earlier_fact(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        sid = await _session_with_tool_use(session_store, "web:admin")
        written = await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "我喝美式不加糖", "layer": "L2"},
            _ctx(sid, tmp_path),
        )

        other = await _session_with_tool_use(session_store, "web:admin")
        result = await _engine(store).assemble(
            session_id=other, messages=[], prompt="我喝什么咖啡"
        )

        assert not written.is_error, written.content[0].text
        assert "美式" in _text(result), "所有者新会话没能召回上一会话存下的事实"

    async def test_owner_sessions_share_exactly_one_key(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        sid = await _session_with_tool_use(session_store, "web:admin")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "部署用 k8s", "layer": "L2"},
            _ctx(sid, tmp_path),
        )

        key_a = memory_scope_of("web:admin:s:aaa", owner=OWNER).key
        key_b = memory_scope_of("web:admin:s:bbb", owner=OWNER).key

        assert key_a == key_b == "owner:me"
        assert len(await store.search(key_b, "k8s", layers=["L2"])) == 1


class TestGuestIsolation:
    async def test_guest_write_does_not_touch_the_owner_key(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        sid = await _session_with_tool_use(session_store, "web:bob")
        written = await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "我喜欢拿铁", "layer": "L2"},
            _ctx(sid, tmp_path),
        )

        owner_hits = await store.search(memory_scope_of("web:admin", owner=OWNER).key, "拿铁")
        guest_hits = await store.search(memory_scope_of("web:bob", owner=OWNER).key, "拿铁")

        assert not written.is_error, written.content[0].text
        assert owner_hits == [], "非所有者的写入落进了所有者的作用域"
        assert len(guest_hits) == 1, "非所有者的写入没有落在它自己的作用域"

    async def test_guest_cannot_recall_owner_memory(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        owner_sid = await _session_with_tool_use(session_store, "web:admin")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "我的车牌是沪A12345", "layer": "L2"},
            _ctx(owner_sid, tmp_path),
        )

        guest_sid = await _session_with_tool_use(session_store, "web:bob")
        result = await _engine(store).assemble(session_id=guest_sid, messages=[], prompt="我的车牌")

        assert "沪A12345" not in _text(result), "非所有者召回到了所有者的记忆"

    async def test_two_guests_are_isolated_from_each_other(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        sid = await _session_with_tool_use(session_store, "web:bob")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "bob 的私事", "layer": "L2"},
            _ctx(sid, tmp_path),
        )

        carol_key = memory_scope_of("web:carol", owner=OWNER).key
        assert await store.search(carol_key, "bob 的私事") == []


class TestLegacyChannelIsolation:
    async def test_feishu_write_does_not_touch_owner_scope(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        sid = await _session_with_tool_use(session_store, "feishu:cli_app:ou_B")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "飞书联系人说的偏好", "layer": "L2"},
            _ctx(sid, tmp_path),
        )

        owner_key = memory_scope_of("web:admin", owner=OWNER).key
        assert await store.search(owner_key, "飞书联系人说的偏好") == [], (
            "飞书会话的记忆落进了所有者作用域"
        )

    async def test_feishu_write_lands_under_its_own_legacy_key(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        sid = await _session_with_tool_use(session_store, "feishu:cli_app:oc_chat")
        written = await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "群里的约定", "layer": "L2"},
            _ctx(sid, tmp_path),
        )

        legacy = memory_scope_of("feishu:cli_app:oc_chat", owner=OWNER)
        assert not written.is_error, written.content[0].text
        assert legacy.kind == "legacy"
        assert legacy.key == "feishu:cli_app:oc_chat"
        assert len(await store.search(legacy.key, "群里的约定")) == 1

    async def test_two_feishu_contacts_do_not_share_memory(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        sid = await _session_with_tool_use(session_store, "feishu:cli_app:ou_A")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "A 的偏好", "layer": "L2"},
            _ctx(sid, tmp_path),
        )

        b_key = memory_scope_of("feishu:cli_app:ou_B", owner=OWNER).key
        assert await store.search(b_key, "A 的偏好") == []


class TestForgetUsesScope:
    async def test_owner_can_forget_owner_memory(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        sid = await _session_with_tool_use(session_store, "web:admin")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "过时的偏好", "layer": "L3"},
            _ctx(sid, tmp_path),
        )
        owner_key = memory_scope_of("web:admin", owner=OWNER).key
        hits = await store.search(owner_key, "过时的偏好")
        assert hits, "前置条件：记忆没有写进去"
        entry = hits[0]

        later = await _session_with_tool_use(session_store, "web:admin")
        result = await ForgetTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c2", "entry_id": entry.id, "reason": "已过时"},
            _ctx(later, tmp_path),
        )

        assert not result.is_error, result.content[0].text
        assert await store.search(owner_key, "过时的偏好") == []

    async def test_guest_cannot_forget_owner_memory(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        owner_sid = await _session_with_tool_use(session_store, "web:admin")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "主人的秘密", "layer": "L3"},
            _ctx(owner_sid, tmp_path),
        )
        owner_key = memory_scope_of("web:admin", owner=OWNER).key
        hits = await store.search(owner_key, "主人的秘密")
        assert hits, "前置条件：记忆没有写进去"
        entry = hits[0]

        guest_sid = await _session_with_tool_use(session_store, "web:bob")
        result = await ForgetTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c2", "entry_id": entry.id, "reason": "想删"},
            _ctx(guest_sid, tmp_path),
        )

        assert result.is_error, "非所有者成功归档了所有者的记忆"
        assert len(await store.search(owner_key, "主人的秘密")) == 1

def _command_ctx(
    session_id: str, session_key: str, store: CompositeMemoryStore, workspace: Path
) -> tuple[CommandContext, list[str]]:
    """构造 /memory 命令真正拿到的上下文：真实 deps.owner + 真实存储。"""
    replies: list[str] = []

    async def _reply(text: str) -> None:
        replies.append(text)

    ctx = CommandContext(
        session_id=session_id,
        session_key=session_key,
        workspace_id="me",
        user_id="me",
        channel="web",
        deps=SimpleNamespace(owner=OWNER),  # type: ignore[arg-type]
        session_router=None,  # type: ignore[arg-type]
        workspace_base=workspace,
        reply=_reply,
        dispatch_user_message=_reply,
        raw={},
        settings=Settings(),
        memory_store=store,
    )
    return ctx, replies


class TestMemoryCommandScope:
    """12.4 —— 走服务端真正调用的 /memory 命令分发，而不是只测工具类。"""

    async def test_owner_command_lists_own_memory(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        sid = await _session_with_tool_use(session_store, "web:admin")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "我住在杭州", "layer": "L2"},
            _ctx(sid, tmp_path),
        )

        ctx, replies = _command_ctx(sid, "web:admin", store, tmp_path)
        await cmd_memory("list", ctx)

        assert len(replies) == 1, replies
        assert "杭州" in replies[0], f"所有者看不到自己的记忆：{replies[0]}"

    async def test_guest_command_is_refused_and_leaks_nothing(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        owner_sid = await _session_with_tool_use(session_store, "web:admin")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "我的银行卡尾号 8888", "layer": "L2"},
            _ctx(owner_sid, tmp_path),
        )

        guest_sid = await _session_with_tool_use(session_store, "web:bob")
        for sub in ("list", "search 银行卡", "stats"):
            ctx, replies = _command_ctx(guest_sid, "web:bob", store, tmp_path)
            await cmd_memory(sub, ctx)

            assert len(replies) == 1, (sub, replies)
            assert "非所有者" in replies[0], f"{sub} 没有被拒绝：{replies[0]}"
            assert "8888" not in replies[0], f"{sub} 泄露了所有者的记忆"

    async def test_same_data_root_has_no_personal_rows_under_guest_key(
        self, store: CompositeMemoryStore, session_store: InMemorySessionStore, tmp_path: Path
    ) -> None:
        owner_sid = await _session_with_tool_use(session_store, "web:admin")
        await MemorizeTool(store, session_store, owner=OWNER).execute(
            {"_call_id": "c1", "content": "只在所有者作用域里", "layer": "L2"},
            _ctx(owner_sid, tmp_path),
        )
        guest_sid = await _session_with_tool_use(session_store, "web:bob")

        guest_key = memory_scope_of(guest_sid, owner=OWNER).key
        owner_key = memory_scope_of(owner_sid, owner=OWNER).key

        assert guest_key != owner_key
        assert await list_for_user(store, guest_key, kind="all") == [], (
            "非所有者键下出现了记忆——个人作用域被写穿了"
        )
        assert len(await list_for_user(store, owner_key, kind="all")) == 1
