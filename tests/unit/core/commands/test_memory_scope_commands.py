"""记忆命令按作用域分流。

三档：所有者读个人键；非所有者账号被拒绝；作用域未覆盖的渠道（飞书等）保持原样。
最后一条不是"顺带放行"——那些命令今天就是全渠道可用的，收回等于在本阶段改了飞书行为。
"""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from zeyi.core.commands.context import CommandContext
from zeyi.core.commands.memory import cmd_memory, memory_command_key
from zeyi.infra.settings import Settings
from zeyi.memory_scope import resolve_owner
from zeyi.storage.memory.base import MemoryEntry

OWNER = resolve_owner(
    web_user_ids=["admin"], configured_web_users=["admin", "bob"], identity="me"
)


def _entry(eid: str, content: str) -> MemoryEntry:
    now = time.time()
    return MemoryEntry(
        id=eid,
        layer="L2",
        type="fact",
        content=content,
        created_at=now,
        updated_at=now,
    )


def _ctx(session_id: str, *, owner=OWNER, reply=None) -> CommandContext:
    deps = MagicMock()
    deps.owner = owner
    return CommandContext(
        session_id=session_id,
        session_key=session_id.split(":s:", 1)[0],
        workspace_id="ws",
        user_id="whoever",
        channel="web",
        deps=deps,
        session_router=MagicMock(),
        workspace_base=Path("/tmp"),
        reply=reply or AsyncMock(),
        dispatch_user_message=AsyncMock(),
        raw={},
        settings=Settings(),
        memory_store=AsyncMock(),
    )


class TestKeyRouting:
    def test_owner_session_reads_the_personal_key(self) -> None:
        key, refusal = memory_command_key(_ctx("web:admin:s:aaa"))
        assert key == "owner:me"
        assert refusal is None

    def test_guest_session_is_refused(self) -> None:
        key, refusal = memory_command_key(_ctx("web:bob:s:bbb"))
        assert key is None
        assert refusal and "非所有者" in refusal

    def test_feishu_session_keeps_its_own_key(self) -> None:
        key, refusal = memory_command_key(_ctx("feishu:cli:user"))
        assert key == "feishu:cli:user", "legacy 会话应原样用自己的键"
        assert refusal is None

    def test_no_owner_configured_falls_back_to_session_key(self) -> None:
        key, refusal = memory_command_key(_ctx("web:user_x", owner=None))
        assert key == "web:user_x"
        assert refusal is None


class TestCommandBehaviour:
    async def test_guest_list_is_rejected_with_reason(self) -> None:
        reply = AsyncMock()
        ctx = _ctx("web:bob:s:bbb", reply=reply)
        ctx.memory_store.search = AsyncMock(return_value=[])

        await cmd_memory("list", ctx)

        assert "非所有者" in reply.await_args[0][0]
        ctx.memory_store.search.assert_not_awaited()

    async def test_guest_search_is_rejected(self) -> None:
        reply = AsyncMock()
        ctx = _ctx("web:bob", reply=reply)
        ctx.memory_store.search = AsyncMock(return_value=[])

        await cmd_memory("search 咖啡", ctx)

        assert "非所有者" in reply.await_args[0][0]
        ctx.memory_store.search.assert_not_awaited()

    async def test_guest_stats_is_rejected(self) -> None:
        reply = AsyncMock()
        await cmd_memory("stats", _ctx("web:bob", reply=reply))
        assert "非所有者" in reply.await_args[0][0]

    async def test_owner_list_queries_the_personal_key(self) -> None:
        reply = AsyncMock()
        ctx = _ctx("web:admin", reply=reply)
        ctx.memory_store.search = AsyncMock(return_value=[])

        await cmd_memory("list", ctx)

        queried_key = ctx.memory_store.search.await_args[0][0]  # type: ignore[union-attr]
        assert queried_key == "owner:me"

    async def test_feishu_list_queries_its_own_key(self) -> None:
        reply = AsyncMock()
        ctx = _ctx("feishu:cli:user", reply=reply)
        ctx.memory_store.search = AsyncMock(return_value=[])

        await cmd_memory("list", ctx)

        queried_key = ctx.memory_store.search.await_args[0][0]  # type: ignore[union-attr]
        assert queried_key == "feishu:cli:user"

    async def test_legacy_session_stats_still_works(self) -> None:
        reply = AsyncMock()
        ctx = _ctx("feishu:cli:user", reply=reply)
        ctx.memory_store.count_by_layer = AsyncMock(return_value={"L1": 1, "L2": 2})

        await cmd_memory("stats", ctx)

        assert "非所有者" not in reply.await_args[0][0]
        assert ctx.memory_store.count_by_layer.await_args[0][0] == "feishu:cli:user"
