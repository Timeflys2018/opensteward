from __future__ import annotations

import re
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from unione.gateway.worker_registry import WorkerRegistry, generate_worker_id


def _redis_with_pipeline() -> AsyncMock:
    """AsyncMock for redis where ``pipeline()`` is sync (matches redis.asyncio).

    The returned pipeline object exposes sync ``zadd`` / ``zremrangebyscore``
    (queue-only, no I/O) plus an async ``execute()``. Tests can read pipeline
    method calls via ``redis.pipeline.return_value.zadd.call_args`` etc.
    """
    redis = AsyncMock()
    pipe = MagicMock()
    pipe.zadd = MagicMock()
    pipe.zremrangebyscore = MagicMock()
    pipe.execute = AsyncMock()
    redis.pipeline = MagicMock(return_value=pipe)
    return redis


class TestGenerateWorkerId:
    def test_format_matches_spec(self) -> None:
        wid = generate_worker_id()
        assert re.match(r"^worker:[^:]+:\d+:[0-9a-f]{4}$", wid), f"unexpected format: {wid}"

    def test_two_calls_return_unique_ids(self) -> None:
        a = generate_worker_id()
        b = generate_worker_id()
        assert a != b


class TestWorkerRegistryWithoutRedis:
    def test_available_false_without_redis(self) -> None:
        reg = WorkerRegistry(worker_id="w1")
        assert reg.available is False

    def test_worker_id_property(self) -> None:
        reg = WorkerRegistry(worker_id="my-worker")
        assert reg.worker_id == "my-worker"

    @pytest.mark.asyncio
    async def test_register_noop_without_redis(self) -> None:
        reg = WorkerRegistry(worker_id="w1")
        await reg.register()

    @pytest.mark.asyncio
    async def test_deregister_noop_without_redis(self) -> None:
        reg = WorkerRegistry(worker_id="w1")
        await reg.deregister()

    @pytest.mark.asyncio
    async def test_active_workers_returns_self_without_redis(self) -> None:
        reg = WorkerRegistry(worker_id="w1")
        workers = await reg.active_workers()
        assert len(workers) == 1
        assert workers[0]["id"] == "w1"
        assert workers[0]["status"] == "healthy"


class TestWorkerRegistryWithRedis:
    def _mock_redis(self) -> AsyncMock:
        return AsyncMock()

    def test_available_true_with_redis(self) -> None:
        redis = self._mock_redis()
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        assert reg.available is True

    @pytest.mark.asyncio
    async def test_register_calls_zadd(self) -> None:
        redis = _redis_with_pipeline()
        reg = WorkerRegistry(redis_client=redis, worker_id="w1", key="unione:workers")
        await reg.register()
        pipe = redis.pipeline.return_value
        pipe.zadd.assert_called_once()
        args = pipe.zadd.call_args
        assert args[0][0] == "unione:workers"
        mapping = args[0][1]
        assert "w1" in mapping
        pipe.execute.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_heartbeat_delegates_to_register(self) -> None:
        redis = _redis_with_pipeline()
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        await reg.heartbeat()
        pipe = redis.pipeline.return_value
        pipe.zadd.assert_called_once()
        pipe.execute.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_deregister_calls_zrem(self) -> None:
        redis = self._mock_redis()
        reg = WorkerRegistry(redis_client=redis, worker_id="w1", key="unione:workers")
        await reg.deregister()
        redis.zrem.assert_called_once_with("unione:workers", "w1")

    @pytest.mark.asyncio
    async def test_active_workers_healthy_status(self) -> None:
        redis = self._mock_redis()
        now = time.time()
        redis.zrangebyscore.return_value = [("w1", now - 5), ("w2", now - 30)]
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        workers = await reg.active_workers()
        assert len(workers) == 2
        assert workers[0]["id"] == "w1"
        assert workers[0]["status"] == "healthy"
        assert workers[1]["id"] == "w2"
        assert workers[1]["status"] == "healthy"

    @pytest.mark.asyncio
    async def test_active_workers_stale_status(self) -> None:
        redis = self._mock_redis()
        now = time.time()
        redis.zrangebyscore.return_value = [("w1", now - 100)]
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        workers = await reg.active_workers()
        assert workers[0]["status"] == "stale"

    @pytest.mark.asyncio
    async def test_active_workers_dead_status(self) -> None:
        redis = self._mock_redis()
        now = time.time()
        redis.zrangebyscore.return_value = [("w1", now - 140)]
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        workers = await reg.active_workers()
        assert workers[0]["status"] == "dead"

    @pytest.mark.asyncio
    async def test_active_workers_bytes_member(self) -> None:
        redis = self._mock_redis()
        now = time.time()
        redis.zrangebyscore.return_value = [(b"w1", now - 5)]
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        workers = await reg.active_workers()
        assert workers[0]["id"] == "w1"

    @pytest.mark.asyncio
    async def test_active_workers_empty_redis(self) -> None:
        redis = self._mock_redis()
        redis.zrangebyscore.return_value = []
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        workers = await reg.active_workers()
        assert workers == []

    @pytest.mark.asyncio
    async def test_active_workers_honors_stale_threshold(self) -> None:
        redis = self._mock_redis()
        now = time.time()
        redis.zrangebyscore.return_value = [
            ("w1", now - 30),
            ("w2", now - 150),
            ("w3", now - 200),
        ]
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        workers = await reg.active_workers(stale_threshold=120)
        assert workers[0]["status"] == "healthy"
        assert workers[1]["status"] == "stale"
        assert workers[2]["status"] == "dead"


class TestDeadWorkerPruning:
    @pytest.mark.asyncio
    async def test_active_workers_prunes_at_10x_stale_threshold(self) -> None:
        redis = AsyncMock()
        redis.zrangebyscore.return_value = []
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        await reg.active_workers(stale_threshold=90.0)
        redis.zremrangebyscore.assert_called_once()
        args = redis.zremrangebyscore.call_args[0]
        assert args[0] == "unione:workers"
        assert args[1] == "-inf"
        cutoff = args[2]
        elapsed = time.time() - cutoff
        assert 895.0 <= elapsed <= 905.0, (
            f"cutoff should be ~900s in the past (10× 90s); got elapsed={elapsed:.1f}"
        )

    @pytest.mark.asyncio
    async def test_active_workers_prune_does_not_remove_stale_workers(self) -> None:
        """A 100s-old worker is 'stale' (recoverable); MUST stay in the ZSET.

        The lazy prune only removes entries older than 10× stale_threshold (900s
        with default), so stale workers (90-135s) and dead workers (135-900s)
        are still visible to /status. Only ancient ghost entries are pruned.
        """
        redis = AsyncMock()
        now = time.time()
        redis.zrangebyscore.return_value = [
            ("w_stale", now - 100),
            ("w_dead_recent", now - 200),
        ]
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        workers = await reg.active_workers(stale_threshold=90.0)
        cutoff = redis.zremrangebyscore.call_args[0][2]
        assert (now - 100) > cutoff
        assert (now - 200) > cutoff
        statuses = {w["id"]: w["status"] for w in workers}
        assert statuses["w_stale"] == "stale"
        assert statuses["w_dead_recent"] == "dead"

    @pytest.mark.asyncio
    async def test_active_workers_prune_failure_does_not_break_query(self) -> None:
        redis = AsyncMock()
        redis.zremrangebyscore.side_effect = RuntimeError("redis flaked")
        now = time.time()
        redis.zrangebyscore.return_value = [("w1", now - 5)]
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        workers = await reg.active_workers()
        assert len(workers) == 1
        assert workers[0]["id"] == "w1"
        assert workers[0]["status"] == "healthy"

    @pytest.mark.asyncio
    async def test_register_prunes_30_day_floor(self) -> None:
        redis = _redis_with_pipeline()
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        await reg.register()
        pipe = redis.pipeline.return_value
        pipe.zremrangebyscore.assert_called_once()
        args = pipe.zremrangebyscore.call_args[0]
        assert args[0] == "unione:workers"
        assert args[1] == "-inf"
        cutoff = args[2]
        elapsed = time.time() - cutoff
        assert 30 * 86400 - 5 <= elapsed <= 30 * 86400 + 5, (
            f"cutoff should be ~30 days in the past; got elapsed={elapsed:.1f}"
        )

    @pytest.mark.asyncio
    async def test_register_zadd_and_prune_in_one_pipeline(self) -> None:
        redis = _redis_with_pipeline()
        reg = WorkerRegistry(redis_client=redis, worker_id="w1")
        await reg.register()
        pipe = redis.pipeline.return_value
        pipe.zadd.assert_called_once()
        pipe.zremrangebyscore.assert_called_once()
        pipe.execute.assert_awaited_once()
        assert redis.pipeline.call_count == 1
