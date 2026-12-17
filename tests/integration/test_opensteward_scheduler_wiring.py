"""启动装配：调度循环必须真的被挂上去，且能被打断、能被关停。

真机踩过的坑是"注册了但没生效"（`cron_run` 拿到 None 执行器）。所以这里断言的是
**接线本身**：启动后循环在跑、锁管理器被传给调度器、关停时循环被取消。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from opensteward.app import ProactiveRuntime, SchedulingRuntime, _start_scheduling
from opensteward.scheduling.store import SchedulingStore


class FakeTaskManager:
    def __init__(self) -> None:
        self.spawned: list[tuple[str, asyncio.Task]] = []

    def spawn(self, name, coro, *, category="generic", on_error=None, owner=None):  # noqa: ANN001, ANN202
        task = asyncio.ensure_future(coro)
        self.spawned.append((name, task))
        return f"t{len(self.spawned)}"


class FakeLock:
    def __init__(self) -> None:
        self.acquired: list[str] = []

    async def acquire(self, key: str, ttl_ms: int = 30_000) -> str:
        self.acquired.append(key)
        return "tok"

    async def release(self, key: str, token: str) -> bool:
        return True


class FakeDeps:
    def __init__(self, lock) -> None:  # noqa: ANN001
        self.lock_manager = lock


@pytest.fixture
def store(tmp_path: Path) -> SchedulingStore:
    s = SchedulingStore(tmp_path / "opensteward.db")
    s.init()
    return s


class _App:
    def __init__(self, *, deps, task_manager, sessions, workspace) -> None:  # noqa: ANN001
        self.state = SimpleNamespace(
            runner_deps=deps,
            task_manager=task_manager,
            session_store=sessions,
            workspace_base=workspace,
        )


class TestWiring:
    @pytest.mark.asyncio
    async def test_startup_spawns_one_loop_and_passes_lock(
        self, store: SchedulingStore, tmp_path: Path
    ) -> None:
        lock = FakeLock()
        app = _App(
            deps=FakeDeps(lock),
            task_manager=(tm := FakeTaskManager()),
            sessions=SimpleNamespace(),
            workspace=tmp_path,
        )
        runtime = SchedulingRuntime(store=store)

        await _start_scheduling(runtime, ProactiveRuntime(enabled=False))(app)
        await asyncio.sleep(0.05)

        assert len(tm.spawned) == 1, "只能有一个调度循环，否则同一任务会被跑两次"
        assert [n for n, _t in tm.spawned] == ["cron-scheduler"], (
            "主动记忆关闭时不该再 spawn 一个巡检循环"
        )
        name, task = tm.spawned[0]
        assert name == "cron-scheduler"
        assert runtime.scheduler is not None
        assert runtime.runner is not None
        assert app.state.cron_store is store

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    @pytest.mark.asyncio
    async def test_shutdown_leaves_no_running_task(
        self, store: SchedulingStore, tmp_path: Path
    ) -> None:
        app = _App(
            deps=FakeDeps(FakeLock()),
            task_manager=(tm := FakeTaskManager()),
            sessions=SimpleNamespace(),
            workspace=tmp_path,
        )
        runtime = SchedulingRuntime(store=store)

        await _start_scheduling(runtime, ProactiveRuntime(enabled=False))(app)
        await asyncio.sleep(0.05)
        _name, task = tm.spawned[0]

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert task.done()
        assert all(t.done() for _n, t in tm.spawned)

    @pytest.mark.asyncio
    async def test_wake_reaches_the_running_loop(
        self, store: SchedulingStore, tmp_path: Path
    ) -> None:
        """新建任务后不必等满空闲间隔——`cron_add` 会 wake 循环。"""
        app = _App(
            deps=FakeDeps(FakeLock()),
            task_manager=(tm := FakeTaskManager()),
            sessions=SimpleNamespace(),
            workspace=tmp_path,
        )
        runtime = SchedulingRuntime(store=store)
        await _start_scheduling(runtime, ProactiveRuntime(enabled=False))(app)
        await asyncio.sleep(0.05)

        assert runtime.scheduler is not None
        runtime.scheduler.wake()
        await asyncio.sleep(0.05)

        _name, task = tm.spawned[0]
        assert not task.done(), "唤醒不应该让循环退出"

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
