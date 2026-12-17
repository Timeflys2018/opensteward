"""通知与调度的接线：用户不在场时结果也能落地。

关键断言是顺序（先落库再推送）与"没人在线不算失败"。这两个搞反或搞错，
产品最核心的承诺——关掉页面、回来还有——就成了空话。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from opensteward.scheduling.notify import NotificationService, WebNotifier
from opensteward.scheduling.runner import JobRunner
from opensteward.scheduling.scheduler import Scheduler
from opensteward.scheduling.store import SchedulingStore
from zeyi.models.session import SessionTree
from zeyi.storage.session.sqlite import SqliteSessionStore


class FakeSessionStore:
    def __init__(self) -> None:
        self.trees: dict[str, SessionTree] = {}
        self.calls: list[tuple[str, str]] = []

    async def load(self, session_id: str):
        self.calls.append(("load", session_id))
        return self.trees.get(session_id)

    async def save_header(self, tree) -> None:
        self.calls.append(("save_header", tree.header.id))
        self.trees[tree.header.id] = tree

    async def append_entry(self, session_id: str, entry, *, leaf_id: str | None = None) -> None:
        self.calls.append(("append_entry", session_id))
        tree = self.trees[session_id]
        tree.entries[entry.id] = entry
        tree.order.append(entry.id)
        tree.leaf_id = leaf_id or entry.id


class FakeNotifier:
    def __init__(self, *, order: list[str], fail: bool = False) -> None:
        self._order = order
        self._fail = fail
        self.payloads: list[dict] = []

    async def push(self, conversation_id: str, payload: dict) -> int:
        self._order.append(f"push:{conversation_id}")
        if self._fail:
            raise RuntimeError("连接已断")
        self.payloads.append(payload)
        return 0


def _store(tmp_path: Path) -> SchedulingStore:
    store = SchedulingStore(tmp_path / "opensteward.db")
    store.init()
    return store


def _new_tree(session_id: str) -> SessionTree:
    return SessionTree.model_validate(
        {"header": {"id": session_id, "workspace_id": "default", "agent_id": "default"}}
    )


class TestNotificationOrder:
    @pytest.mark.asyncio
    async def test_persist_before_push(self, tmp_path: Path) -> None:
        order: list[str] = []
        store = _store(tmp_path)
        sessions = FakeSessionStore()
        sessions.load = _ordered_load(sessions, order)  # type: ignore[method-assign]

        service = NotificationService(
            store=store, session_store=sessions, notifier=FakeNotifier(order=order)
        )

        result = await service.deliver(
            job_id="job_1", conversation_id="web:admin:main", text="今天 3 个会"
        )

        assert result.persisted is True
        assert order.index("append_entry") < order.index("push:web:admin:main"), (
            "必须先落库再推送，否则页面关着时结论就丢了"
        )
        assert result.notification_id
        assert store.pending_notifications() == [], "推送完成后要标记已投递"

    @pytest.mark.asyncio
    async def test_persist_failure_does_not_report_delivery(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        sessions = FakeSessionStore()

        async def boom(*_a, **_k):
            raise OSError("磁盘满")

        sessions.save_header = boom  # type: ignore[method-assign]

        class Recorder:
            def __init__(self) -> None:
                self.calls = 0

            async def push(self, conversation_id: str, payload: dict) -> int:
                self.calls += 1
                return 1

        recorder = Recorder()
        service = NotificationService(store=store, session_store=sessions, notifier=recorder)

        result = await service.deliver(
            job_id="job_1", conversation_id="web:admin:main", text="结论"
        )

        assert result.persisted is False
        assert result.error and "磁盘满" in result.error
        assert recorder.calls == 0, "落库失败时不能推送，否则用户以为已送达"

    @pytest.mark.asyncio
    async def test_nobody_online_is_not_an_error(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        sessions = FakeSessionStore()
        service = NotificationService(
            store=store, session_store=sessions, notifier=FakeNotifier(order=[])
        )

        result = await service.deliver(
            job_id="job_1", conversation_id="web:admin:main", text="结论"
        )

        assert result.persisted is True
        assert result.pushed_to == 0
        assert result.error is None

    @pytest.mark.asyncio
    async def test_payload_carries_job_identity(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        sessions = FakeSessionStore()
        notifier = FakeNotifier(order=[])
        service = NotificationService(store=store, session_store=sessions, notifier=notifier)

        await service.deliver(
            job_id="job_9", conversation_id="web:admin:main", text="结论", job_title="看日程"
        )

        assert notifier.payloads[0]["source"] == "cron"
        assert notifier.payloads[0]["job_id"] == "job_9"


class TestWebNotifier:
    @pytest.mark.asyncio
    async def test_pushes_to_every_connection_of_that_user(self) -> None:
        sent: list[str] = []

        class Conn:
            async def send_text(self, payload: str) -> None:
                sent.append(payload)

        class Registry:
            def get_connections(self, user_id: str) -> set:
                return {Conn(), Conn()} if user_id == "admin" else set()

        count = await WebNotifier(Registry()).push("web:admin:main", {"text": "结论"})

        assert count == 2
        assert all("chat.notify" in s for s in sent)

    @pytest.mark.asyncio
    async def test_unknown_user_is_zero_not_error(self) -> None:
        class Registry:
            def get_connections(self, user_id: str) -> set:
                return set()

        assert await WebNotifier(Registry()).push("cron:weird", {"text": "x"}) == 0


class TestScheduler:
    def _worker(self, tmp_path: Path, *, conclusion: str = "有变化"):
        store = _store(tmp_path)

        class Engine:
            async def run(self, request, deps, *, tool_workspace_path):
                class R:
                    final_text = conclusion
                    terminated_by = "done"

                return R()

        sessions = FakeSessionStore()
        notifications = NotificationService(
            store=store, session_store=sessions, notifier=FakeNotifier(order=[])
        )
        runner = JobRunner(
            store=store,
            engine=Engine(),
            deps=object(),
            workspace_root=tmp_path,
            gated_tools=["bash"],
        )
        scheduler = Scheduler(store=store, runner=runner, notifications=notifications)
        return store, scheduler, sessions

    @pytest.mark.asyncio
    async def test_tick_runs_due_job_and_delivers(self, tmp_path: Path) -> None:
        store, scheduler, sessions = self._worker(tmp_path)
        now = datetime.now(UTC)
        job_id = store.add_job(
            user_id="admin",
            prompt="看日程",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        store.set_next_due(job_id, (now - timedelta(minutes=1)).isoformat())

        executed = await scheduler.tick()

        assert executed == [job_id]
        assert sessions.trees["web:admin:main"].order, "结论必须写进目标会话"
        assert store.list_runs(job_id)[0].status == "ok"
        assert store.get_job(job_id).next_due_at > now.isoformat()  # type: ignore[union-attr]

    @pytest.mark.asyncio
    async def test_not_due_job_is_skipped(self, tmp_path: Path) -> None:
        store, scheduler, _ = self._worker(tmp_path)
        job_id = store.add_job(
            user_id="admin",
            prompt="p",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        store.set_next_due(job_id, "2030-01-01T00:00:00+00:00")

        assert await scheduler.tick() == []

    @pytest.mark.asyncio
    async def test_missed_runs_are_recorded_not_replayed(self, tmp_path: Path) -> None:
        store, scheduler, _ = self._worker(tmp_path)
        now = datetime.now(UTC)
        job_id = store.add_job(
            user_id="admin",
            prompt="p",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        store.set_next_due(job_id, (now - timedelta(hours=25)).isoformat())

        await scheduler.tick()

        statuses = [r.status for r in store.list_runs(job_id)]
        assert "missed" in statuses, "停机期间的错过要留痕，而不是静默跳过"
        assert statuses.count("ok") == 1, "只补跑一次，不补发积压"

    @pytest.mark.asyncio
    async def test_once_job_finishes(self, tmp_path: Path) -> None:
        store, scheduler, _ = self._worker(tmp_path)
        once_at = datetime.now(UTC) - timedelta(minutes=1)
        job_id = store.add_job(
            user_id="admin",
            prompt="p",
            schedule_kind="once",
            schedule_value=once_at.isoformat(),
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        store.set_next_due(job_id, once_at.isoformat())

        await scheduler.tick()

        assert store.get_job(job_id).status == "done"  # type: ignore[union-attr]

    @pytest.mark.asyncio
    async def test_wake_interrupts_sleep(self, tmp_path: Path) -> None:
        store, scheduler, _ = self._worker(tmp_path)
        task = asyncio.create_task(scheduler.run_forever())
        await asyncio.sleep(0.05)

        scheduler.wake()
        await asyncio.sleep(0.05)

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    @pytest.mark.asyncio
    async def test_cancel_leaves_no_running_task(self, tmp_path: Path) -> None:
        store, scheduler, _ = self._worker(tmp_path)
        task = asyncio.create_task(scheduler.run_forever())
        await asyncio.sleep(0.05)

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert task.done()


def _ordered_load(sessions: FakeSessionStore, order: list[str]):
    async def _load(session_id: str):
        order.append("append_entry")
        return None

    return _load


@pytest.mark.asyncio
async def test_sqlite_store_smoke(tmp_path: Path) -> None:
    """真会话存储上跑一遍，确保 MessageEntry 的字段与真实 schema 相容。"""
    store = _store(tmp_path)
    real = SqliteSessionStore(tmp_path / "sessions.db")
    service = NotificationService(store=store, session_store=real)

    result = await service.deliver(
        job_id="job_1", conversation_id="web:admin:main", text="真实落库"
    )

    assert result.persisted is True
    tree = await real.load("web:admin:main")
    assert tree is not None
    assert any(e.role == "assistant" for e in tree.entries.values())


@pytest.mark.asyncio
async def test_persisted_entry_carries_source_metadata(tmp_path: Path) -> None:
    """前端要能区分"后台任务的结论"与"用户对话里的回复"，来源必须落进消息本身。"""
    store = _store(tmp_path)
    real = SqliteSessionStore(tmp_path / "sessions.db")
    service = NotificationService(store=store, session_store=real)

    await service.deliver(job_id="job_7", conversation_id="web:admin:main", text="结论")

    tree = await real.load("web:admin:main")
    assert tree is not None
    entries = [e for e in tree.entries.values() if e.role == "assistant"]
    assert entries[-1].metadata == {"source": "cron", "job_id": "job_7"}
