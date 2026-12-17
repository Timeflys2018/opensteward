"""调度存储：任务、运行历史、通知。

三条会真出问题的：ID 不稳定（用户没法引用"那个任务"）、运行历史被覆盖（"跑了吗"答不上来）、
通知先推送后落库（页面关着就丢了）。所以断言集中在"稳定 ID""追加式历史""落库成功才算送达"。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from opensteward.scheduling.store import SchedulingStore


@pytest.fixture
def store(tmp_path: Path) -> SchedulingStore:
    s = SchedulingStore(tmp_path / "opensteward.db")
    s.init()
    return s


def test_add_and_read_back_all_fields(store: SchedulingStore) -> None:
    job_id = store.add_job(
        user_id="admin",
        prompt="每天早上七点半看看今天的日程",
        schedule_kind="daily",
        schedule_value="07:30",
        timezone="Asia/Shanghai",
        deliver_to="web:admin:main",
        preauth=[{"tool": "bash", "target": "mico"}],
    )

    job = store.get_job(job_id)

    assert job is not None
    assert job.id == job_id
    assert job.prompt == "每天早上七点半看看今天的日程"
    assert job.schedule_kind == "daily"
    assert job.schedule_value == "07:30"
    assert job.timezone == "Asia/Shanghai"
    assert job.deliver_to == "web:admin:main"
    assert job.status == "active"
    assert job.preauth == [{"tool": "bash", "target": "mico"}]


def test_id_is_stable_across_updates(store: SchedulingStore) -> None:
    job_id = store.add_job(
        user_id="admin",
        prompt="p",
        schedule_kind="every",
        schedule_value="5m",
        timezone="Asia/Shanghai",
        deliver_to="web:admin:main",
        preauth=[],
    )

    store.update_job(job_id, prompt="改过的正文", schedule_value="10m")

    job = store.get_job(job_id)
    assert job is not None
    assert job.id == job_id
    assert job.prompt == "改过的正文"
    assert job.schedule_value == "10m"


def test_runs_are_append_only_and_ordered(store: SchedulingStore) -> None:
    job_id = store.add_job(
        user_id="admin",
        prompt="p",
        schedule_kind="every",
        schedule_value="5m",
        timezone="Asia/Shanghai",
        deliver_to="web:admin:main",
        preauth=[],
    )

    first = store.start_run(job_id)
    store.finish_run(first, status="ok", summary="没变化")
    second = store.start_run(job_id)
    store.finish_run(second, status="failed", summary="", error="连接器不可用")

    runs = store.list_runs(job_id)

    assert [r.id for r in runs] == [second, first], "最新的一条必须排在最前"
    assert runs[0].status == "failed"
    assert runs[0].error == "连接器不可用"
    assert runs[1].status == "ok"
    assert runs[1].summary == "没变化"


def test_notification_is_persisted_before_delivery(store: SchedulingStore) -> None:
    job_id = store.add_job(
        user_id="admin",
        prompt="p",
        schedule_kind="every",
        schedule_value="5m",
        timezone="Asia/Shanghai",
        deliver_to="web:admin:main",
        preauth=[],
    )

    notification_id = store.record_notification(
        job_id=job_id, conversation_id="web:admin:main", message={"role": "assistant", "text": "结论"}
    )

    pending = store.pending_notifications()
    assert [n.id for n in pending] == [notification_id]
    store.mark_delivered(notification_id)
    assert store.pending_notifications() == []


def test_due_jobs_respects_time_and_status(store: SchedulingStore) -> None:
    due = store.add_job(
        user_id="admin",
        prompt="到点了",
        schedule_kind="every",
        schedule_value="5m",
        timezone="UTC",
        deliver_to="web:admin:main",
        preauth=[],
    )
    later = store.add_job(
        user_id="admin",
        prompt="还没到",
        schedule_kind="every",
        schedule_value="5m",
        timezone="UTC",
        deliver_to="web:admin:main",
        preauth=[],
    )
    paused = store.add_job(
        user_id="admin",
        prompt="已暂停",
        schedule_kind="every",
        schedule_value="5m",
        timezone="UTC",
        deliver_to="web:admin:main",
        preauth=[],
    )
    store.set_next_due(due, "2026-12-06T00:00:00+00:00")
    store.set_next_due(later, "2030-01-01T00:00:00+00:00")
    store.set_next_due(paused, "2026-12-06T00:00:00+00:00")
    store.set_status(paused, "paused")

    ids = [j.id for j in store.due_jobs("2026-12-06T01:00:00+00:00")]

    assert ids == [due]


def test_jobs_are_isolated_by_user(store: SchedulingStore) -> None:
    store.add_job(
        user_id="admin",
        prompt="admin 的",
        schedule_kind="every",
        schedule_value="5m",
        timezone="UTC",
        deliver_to="web:admin:main",
        preauth=[],
    )
    store.add_job(
        user_id="other",
        prompt="别人的",
        schedule_kind="every",
        schedule_value="5m",
        timezone="UTC",
        deliver_to="web:other:main",
        preauth=[],
    )

    assert [j.prompt for j in store.list_jobs("admin")] == ["admin 的"]
    assert store.get_job_for_user(store.list_jobs("other")[0].id, "admin") is None


def test_schema_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "opensteward.db"
    first = SchedulingStore(path)
    first.init()
    first.add_job(
        user_id="admin",
        prompt="p",
        schedule_kind="every",
        schedule_value="5m",
        timezone="UTC",
        deliver_to="web:admin:main",
        preauth=[],
    )

    second = SchedulingStore(path)
    second.init()

    assert len(second.list_jobs("admin")) == 1
