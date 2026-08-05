"""Tests for InMemoryRedis — Redis-like in-process fallback.

Verifies the subset of Redis commands used by WorkingMemoryHook,
UpdateWorkingMemoryTool, SopCandidateTracker, and CuratorStateStore.
"""

from __future__ import annotations

import pytest

from pyclaw.storage.inmemory_redis import InMemoryRedis


@pytest.fixture
def r() -> InMemoryRedis:
    return InMemoryRedis()


class TestInMemoryRedisStrings:
    async def test_set_then_get(self, r: InMemoryRedis) -> None:
        await r.set("key", "value")
        assert await r.get("key") == "value"

    async def test_get_missing_returns_none(self, r: InMemoryRedis) -> None:
        assert await r.get("missing") is None

    async def test_set_nx_does_not_overwrite(self, r: InMemoryRedis) -> None:
        await r.set("key", "first", nx=True)
        result = await r.set("key", "second", nx=True)
        assert result is None
        assert await r.get("key") == "first"

    async def test_set_without_nx_overwrites(self, r: InMemoryRedis) -> None:
        await r.set("key", "first")
        await r.set("key", "second")
        assert await r.get("key") == "second"


class TestInMemoryRedisHashes:
    async def test_hset_then_hget(self, r: InMemoryRedis) -> None:
        await r.hset("hash", "field", "value")
        assert await r.hget("hash", "field") == "value"

    async def test_hget_missing_field_returns_none(self, r: InMemoryRedis) -> None:
        assert await r.hget("hash", "missing") is None

    async def test_hgetall_returns_all_fields(self, r: InMemoryRedis) -> None:
        await r.hset("hash", "a", "1")
        await r.hset("hash", "b", "2")
        result = await r.hgetall("hash")
        assert result == {"a": "1", "b": "2"}

    async def test_hgetall_empty_returns_empty_dict(self, r: InMemoryRedis) -> None:
        assert await r.hgetall("missing") == {}

    async def test_hdel_removes_fields(self, r: InMemoryRedis) -> None:
        await r.hset("hash", "a", "1")
        await r.hset("hash", "b", "2")
        removed = await r.hdel("hash", "a")
        assert removed == 1
        assert await r.hget("hash", "a") is None
        assert await r.hget("hash", "b") == "2"

    async def test_hdel_multiple(self, r: InMemoryRedis) -> None:
        await r.hset("hash", "a", "1")
        await r.hset("hash", "b", "2")
        await r.hset("hash", "c", "3")
        removed = await r.hdel("hash", "a", "c")
        assert removed == 2

    async def test_hlen(self, r: InMemoryRedis) -> None:
        await r.hset("hash", "a", "1")
        await r.hset("hash", "b", "2")
        assert await r.hlen("hash") == 2

    async def test_hlen_empty(self, r: InMemoryRedis) -> None:
        assert await r.hlen("missing") == 0

    async def test_hset_overwrite(self, r: InMemoryRedis) -> None:
        await r.hset("hash", "field", "first")
        await r.hset("hash", "field", "second")
        assert await r.hget("hash", "field") == "second"


class TestInMemoryRedisLists:
    async def test_rpush_then_lrange(self, r: InMemoryRedis) -> None:
        await r.rpush("list", "a")
        await r.rpush("list", "b")
        await r.rpush("list", "c")
        assert await r.lrange("list", 0, -1) == ["a", "b", "c"]

    async def test_lrange_with_stop_index(self, r: InMemoryRedis) -> None:
        await r.rpush("list", "a")
        await r.rpush("list", "b")
        await r.rpush("list", "c")
        assert await r.lrange("list", 0, 1) == ["a", "b"]

    async def test_lrange_empty(self, r: InMemoryRedis) -> None:
        assert await r.lrange("missing", 0, -1) == []

    async def test_lpop(self, r: InMemoryRedis) -> None:
        await r.rpush("list", "a")
        await r.rpush("list", "b")
        assert await r.lpop("list") == "a"
        assert await r.lrange("list", 0, -1) == ["b"]

    async def test_lpop_empty_returns_none(self, r: InMemoryRedis) -> None:
        assert await r.lpop("missing") is None


class TestInMemoryRedisExpire:
    async def test_expire_returns_true(self, r: InMemoryRedis) -> None:
        await r.set("key", "value")
        assert await r.expire("key", 3600) is True


class TestInMemoryRedisIntegrationWithComponents:
    """Verify InMemoryRedis works as a drop-in redis_client for real components."""

    async def test_works_with_working_memory_hook(self, r: InMemoryRedis) -> None:
        from pathlib import Path

        from pyclaw.core.agent.hooks.working_memory_hook import WorkingMemoryHook
        from pyclaw.core.agent.run_control import RunControl
        from pyclaw.core.agent.tools.registry import ToolContext
        from pyclaw.core.agent.tools.update_working_memory import UpdateWorkingMemoryTool
        from pyclaw.core.hooks import PromptBuildContext

        hook = WorkingMemoryHook(r)
        ctx = PromptBuildContext(
            session_id="s1",
            workspace_id="default",
            agent_id="default",
        )

        tool = UpdateWorkingMemoryTool(r)
        tc = ToolContext(
            workspace_id="default",
            workspace_path=Path("/tmp"),
            session_id="s1",
            abort=RunControl().abort_event,
            extras={},
        )
        result = await tool.execute({"key": "goal", "value": "deploy v2", "_call_id": "c1"}, tc)
        assert not result.is_error

        build_result = await hook.before_prompt_build(ctx)
        assert build_result is not None
        assert "goal" in build_result.append
        assert "deploy v2" in build_result.append

    async def test_works_with_curator_state_store(self, r: InMemoryRedis) -> None:
        from pyclaw.core.curator_state import CuratorStateStore

        store = CuratorStateStore(r)
        assert await store.get_last_scan_at() is None

        await store.mark_scan_completed()
        ts = await store.get_last_scan_at()
        assert ts is not None

        await store.seed_if_missing()
        ts2 = await store.get_last_scan_at()
        assert ts2 == ts  # seed should not overwrite
