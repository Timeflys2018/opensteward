from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from pyclaw.core.agent.handoff_store import (
    HandoffRequestEntry,
    PendingHandoffStore,
    composite_subkey,
)


def _entry(
    *,
    target: str = "reviewer",
    task: str = "review the diff for security",
    source_subagent: str = "coder",
    source_sub_session_id: str = "ses_main#sub:abc123def456",
    source_chain_id: str = "chain-1",
    source_hop_index: int = 0,
    source_effective_hop_index: int = 0,
) -> HandoffRequestEntry:
    return HandoffRequestEntry(
        target=target,
        task=task,
        context_hint=None,
        source_subagent=source_subagent,
        source_sub_session_id=source_sub_session_id,
        source_chain_id=source_chain_id,
        source_hop_index=source_hop_index,
        source_effective_hop_index=source_effective_hop_index,
    )


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.delete_calls: list[tuple[str, ...]] = []

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.store[key] = value
        self.ttls[key] = ttl

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def delete(self, *keys: str) -> int:
        self.delete_calls.append(tuple(keys))
        n = 0
        for k in keys:
            if k in self.store:
                del self.store[k]
                n += 1
        return n

    async def hgetall(self, key: str) -> dict[str, Any]:
        return {}

    async def hset(self, key: str, mapping: dict[str, str]) -> int:
        return 0

    async def expire(self, key: str, ttl: int) -> int:
        if key in self.store:
            self.ttls[key] = ttl
            return 1
        return 0


class TestCompositeKey:
    def test_includes_source_sub_session_id(self) -> None:
        k = composite_subkey(
            source_sub_session_id="ses_main#sub:aaaaaaaaaaaa",
            target="reviewer",
            task="review the diff for security",
        )
        assert k.startswith("ses_main#sub:aaaaaaaaaaaa|reviewer|")

    def test_same_target_task_diff_session_keys_differ(self) -> None:
        k1 = composite_subkey(
            source_sub_session_id="s1#sub:aaa",
            target="reviewer",
            task="review the diff",
        )
        k2 = composite_subkey(
            source_sub_session_id="s2#sub:bbb",
            target="reviewer",
            task="review the diff",
        )
        assert k1 != k2

    def test_task_hash_is_12_chars(self) -> None:
        k = composite_subkey(
            source_sub_session_id="x", target="reviewer", task="some task content"
        )
        parts = k.split("|")
        assert len(parts[2]) == 12


class TestInMemoryOnly:
    @pytest.mark.asyncio
    async def test_insert_returns_subkey_and_records_entry(self) -> None:
        store = PendingHandoffStore()
        subkey = await store.insert(
            session_id="s1", entry=_entry(), current_turn=1
        )
        entries = await store.get_all("s1")
        assert len(entries) == 1
        assert entries[0].insertion_seq == 1
        assert entries[0].insertion_turn == 1
        assert subkey == composite_subkey(
            source_sub_session_id=entries[0].source_sub_session_id,
            target=entries[0].target,
            task=entries[0].task,
        )

    @pytest.mark.asyncio
    async def test_insertion_seq_monotonic_per_session(self) -> None:
        store = PendingHandoffStore()
        await store.insert(
            session_id="s1",
            entry=_entry(source_sub_session_id="s1#sub:aaa", task="task one alpha"),
            current_turn=1,
        )
        await store.insert(
            session_id="s1",
            entry=_entry(source_sub_session_id="s1#sub:bbb", task="task two beta"),
            current_turn=1,
        )
        entries = sorted(await store.get_all("s1"), key=lambda e: e.insertion_seq)
        assert [e.insertion_seq for e in entries] == [1, 2]

    @pytest.mark.asyncio
    async def test_session_isolation(self) -> None:
        store = PendingHandoffStore()
        await store.insert(session_id="s1", entry=_entry(), current_turn=1)
        await store.insert(session_id="s2", entry=_entry(), current_turn=1)
        assert len(await store.get_all("s1")) == 1
        assert len(await store.get_all("s2")) == 1
        assert (await store.get_all("s3")) == []

    @pytest.mark.asyncio
    async def test_consume_removes_entry(self) -> None:
        store = PendingHandoffStore()
        subkey = await store.insert(
            session_id="s1", entry=_entry(), current_turn=1
        )
        consumed = await store.consume("s1", subkey)
        assert consumed is True
        assert await store.get_all("s1") == []

    @pytest.mark.asyncio
    async def test_consume_unknown_subkey_returns_false(self) -> None:
        store = PendingHandoffStore()
        consumed = await store.consume("s1", "nonexistent|key|hash")
        assert consumed is False

    @pytest.mark.asyncio
    async def test_clear_session_removes_all_entries(self) -> None:
        store = PendingHandoffStore()
        await store.insert(
            session_id="s1",
            entry=_entry(source_sub_session_id="s#sub:a", task="task one alpha"),
            current_turn=1,
        )
        await store.insert(
            session_id="s1",
            entry=_entry(source_sub_session_id="s#sub:b", task="task two beta"),
            current_turn=1,
        )
        n = await store.clear_session("s1")
        assert n == 2
        assert await store.get_all("s1") == []


class TestExpiry:
    @pytest.mark.asyncio
    async def test_expire_aged_returns_entries_at_or_past_ttl(self) -> None:
        store = PendingHandoffStore()
        await store.insert(
            session_id="s1",
            entry=_entry(task="old task aged out completely"),
            current_turn=0,
        )
        await store.insert(
            session_id="s1",
            entry=_entry(
                source_sub_session_id="s#sub:b",
                task="new task fresh insertion now",
            ),
            current_turn=2,
        )
        expired = await store.expire_aged("s1", current_turn=3, ttl_turns=3)
        assert len(expired) == 1
        assert expired[0].task == "old task aged out completely"
        survivors = await store.get_all("s1")
        assert len(survivors) == 1
        assert survivors[0].task == "new task fresh insertion now"

    @pytest.mark.asyncio
    async def test_expire_aged_no_expiry_when_none_aged(self) -> None:
        store = PendingHandoffStore()
        await store.insert(session_id="s1", entry=_entry(), current_turn=5)
        expired = await store.expire_aged("s1", current_turn=6, ttl_turns=3)
        assert expired == []
        assert len(await store.get_all("s1")) == 1


class TestRedisPersistence:
    @pytest.mark.asyncio
    async def test_insertion_writes_through_to_redis(self) -> None:
        redis = _FakeRedis()
        store = PendingHandoffStore(redis_client=redis, ttl_seconds=1800)
        await store.insert(session_id="s1", entry=_entry(), current_turn=1)

        session_hash = hashlib.sha256(b"s1").hexdigest()[:32]
        primary_key = f"pyclaw:handoff:pending:{session_hash}"
        lookup_key = f"pyclaw:handoff:session_lookup:{session_hash}"

        assert primary_key in redis.store
        assert lookup_key in redis.store
        assert redis.store[lookup_key] == "s1"
        assert redis.ttls[primary_key] == 1800
        payload = json.loads(redis.store[primary_key])
        assert payload["insertion_seq"] == 1
        assert len(payload["entries"]) == 1

    @pytest.mark.asyncio
    async def test_session_id_with_special_chars_hashed_safely(self) -> None:
        redis = _FakeRedis()
        store = PendingHandoffStore(redis_client=redis)
        nasty_session = "feishu:tenant_a:user_42\r\n*"
        await store.insert(
            session_id=nasty_session, entry=_entry(), current_turn=1
        )
        for key in redis.store:
            assert "\r" not in key
            assert "\n" not in key
            assert "*" not in key

    @pytest.mark.asyncio
    async def test_clear_session_deletes_both_redis_keys_atomically(self) -> None:
        redis = _FakeRedis()
        store = PendingHandoffStore(redis_client=redis)
        await store.insert(session_id="s1", entry=_entry(), current_turn=1)
        assert len(redis.store) == 2

        await store.clear_session("s1")
        assert redis.store == {}

        last_delete = redis.delete_calls[-1]
        assert any("pyclaw:handoff:pending:" in k for k in last_delete)
        assert any("pyclaw:handoff:session_lookup:" in k for k in last_delete)

    @pytest.mark.asyncio
    async def test_reverse_lookup_disabled_does_not_write_lookup_key(self) -> None:
        redis = _FakeRedis()
        store = PendingHandoffStore(
            redis_client=redis, reverse_lookup_enabled=False
        )
        await store.insert(session_id="s1", entry=_entry(), current_turn=1)
        for key in redis.store:
            assert "session_lookup" not in key

    @pytest.mark.asyncio
    async def test_consume_removes_from_redis(self) -> None:
        redis = _FakeRedis()
        store = PendingHandoffStore(redis_client=redis)
        subkey = await store.insert(
            session_id="s1", entry=_entry(), current_turn=1
        )
        await store.consume("s1", subkey)

        session_hash = hashlib.sha256(b"s1").hexdigest()[:32]
        primary_key = f"pyclaw:handoff:pending:{session_hash}"
        assert primary_key not in redis.store


class TestWorkerFailoverHydration:
    @pytest.mark.asyncio
    async def test_hydrate_from_redis_reconstructs_dict(self) -> None:
        redis_w1 = _FakeRedis()
        store_w1 = PendingHandoffStore(redis_client=redis_w1)
        await store_w1.insert(session_id="s1", entry=_entry(), current_turn=2)

        store_w2 = PendingHandoffStore(redis_client=redis_w1)
        n = await store_w2.hydrate_from_redis("s1")
        assert n == 1

        entries = await store_w2.get_all("s1")
        assert len(entries) == 1
        assert entries[0].target == "reviewer"
        assert entries[0].insertion_turn == 2

    @pytest.mark.asyncio
    async def test_hydrate_no_redis_data_returns_zero(self) -> None:
        redis = _FakeRedis()
        store = PendingHandoffStore(redis_client=redis)
        n = await store.hydrate_from_redis("s_never_used")
        assert n == 0
        assert await store.get_all("s_never_used") == []

    @pytest.mark.asyncio
    async def test_hydrate_no_redis_client_returns_zero(self) -> None:
        store = PendingHandoffStore(redis_client=None)
        n = await store.hydrate_from_redis("s1")
        assert n == 0


class TestRedisFailureGracefulDegradation:
    @pytest.mark.asyncio
    async def test_insertion_continues_when_redis_fails(self) -> None:
        class _BrokenRedis:
            async def setex(self, *a, **k):
                raise ConnectionError("redis down")

            async def get(self, *a, **k):
                return None

            async def delete(self, *a, **k):
                raise ConnectionError("redis down")

            async def hgetall(self, *a, **k):
                return {}

            async def hset(self, *a, **k):
                return 0

            async def expire(self, *a, **k):
                return 0

        store = PendingHandoffStore(redis_client=_BrokenRedis())
        await store.insert(session_id="s1", entry=_entry(), current_turn=1)
        entries = await store.get_all("s1")
        assert len(entries) == 1
