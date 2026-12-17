"""状态面板存储层：归属解析、去重、幂等与三分态。

这些测试只覆盖"谁能看到哪一行"与"重复操作会不会被当成两次"——
面板的价值全押在这两件事上，其余都是展示。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opensteward.status.store import StatusStore, owner_of_session


@pytest.fixture()
def store(tmp_path: Path) -> StatusStore:
    from opensteward.scheduling.store import SchedulingStore

    path = tmp_path / "opensteward.db"
    # 真库：job_denials 对 cron_jobs 有外键，级联要靠它。
    SchedulingStore(path).init()
    s = StatusStore(path)
    s.init()
    return s


def _add_job(path: Path, *, user: str = "admin") -> str:
    from opensteward.scheduling.store import SchedulingStore

    return SchedulingStore(path).add_job(
        user_id=user,
        prompt="查一下",
        schedule_kind="every",
        schedule_value="1h",
        timezone="Asia/Shanghai",
        deliver_to=f"web:{user}:main",
        preauth=[],
    )


class TestOwnerParsing:
    def test_web_session_yields_owner(self) -> None:
        assert owner_of_session("web:admin:main") == "admin"

    def test_nested_conversation_id_keeps_first_segment(self) -> None:
        assert owner_of_session("web:admin:cron:job_abc") == "admin"

    @pytest.mark.parametrize(
        "session_id",
        ["", "web", "web:", "web::main", "cron:admin:job_1", "feishu:ou_123"],
    )
    def test_non_web_shapes_are_rejected(self, session_id: str) -> None:
        assert owner_of_session(session_id) is None


class TestApprovalEvents:
    def test_records_web_row_with_owner_from_session(self, store: StatusStore) -> None:
        assert (
            store.record_event(
                session_id="web:admin:main",
                channel="web",
                tool_name="write",
                decision="approve",
                decided_by="user",
                elapsed_ms=42,
            )
            is True
        )
        rows = store.list_timeline("admin")
        assert len(rows) == 1
        assert rows[0].owner_key == "admin"
        assert rows[0].elapsed_ms == 42

    def test_feishu_row_is_dropped(self, store: StatusStore) -> None:
        assert (
            store.record_event(
                session_id="feishu:ou_123",
                channel="feishu",
                tool_name="write",
                decision="approve",
                decided_by="user",
                elapsed_ms=1,
            )
            is False
        )
        assert store.list_timeline("ou_123") == []
        assert store.dropped == 1

    def test_non_web_channel_is_dropped_even_with_web_shaped_session(
        self, store: StatusStore
    ) -> None:
        """渠道检查要能独立生效：正文形状对了也不许进。

        真实调用里飞书的会话键本来就不是 `web:` 形状，所以这条是第二道闸；
        没有它，将来某个调用方传了网页形状的键加别的渠道就没东西挡了。
        """
        assert (
            store.record_event(
                session_id="web:admin:main",
                channel="feishu",
                tool_name="write",
                decision="approve",
                decided_by="user",
                elapsed_ms=0,
            )
            is False
        )
        assert store.list_timeline("admin") == []

    def test_unattributable_web_row_is_dropped(self, store: StatusStore) -> None:
        assert (
            store.record_event(
                session_id="cron:admin:job_1",
                channel="web",
                tool_name="write",
                decision="deny",
                decided_by="auto:timeout",
                elapsed_ms=60000,
            )
            is False
        )
        assert store.dropped == 1

    def test_timeline_excludes_automatic_allowances(self, store: StatusStore) -> None:
        """自动放行不是"用户做的决定"，不进时间线。"""
        for decided_by in ("user", "auto:timeout", "auto:no-hook"):
            assert store.record_event(
                session_id="web:admin:main",
                channel="web",
                tool_name="bash",
                decision="approve",
                decided_by=decided_by,
                elapsed_ms=0,
            )
        for decided_by in ("auto:not-gated", "auto:read-only", "auto:yolo", "auto:bash-smart-read"):
            assert store.record_event(
                session_id="web:admin:main",
                channel="web",
                tool_name="read",
                decision="approve",
                decided_by=decided_by,
                elapsed_ms=0,
            )
        rows = store.list_timeline("admin")
        assert {r.decided_by for r in rows} == {"user", "auto:timeout", "auto:no-hook"}

    def test_events_are_isolated_per_owner(self, store: StatusStore) -> None:
        store.record_event(
            session_id="web:admin:main",
            channel="web",
            tool_name="write",
            decision="approve",
            decided_by="user",
            elapsed_ms=0,
        )
        store.record_event(
            session_id="web:bob:main",
            channel="web",
            tool_name="write",
            decision="deny",
            decided_by="user",
            elapsed_ms=0,
        )
        assert [r.tool_name for r in store.list_timeline("bob")] == ["write"]
        assert len(store.list_timeline("admin")) == 1

    def test_collector_status_distinguishes_three_states(self, store: StatusStore) -> None:
        empty = store.collector_status(installed=True, level_ok=True)
        assert empty.last_row_at is None and empty.web_rows == 0

        store.record_event(
            session_id="web:admin:main",
            channel="web",
            tool_name="write",
            decision="deny",
            decided_by="user",
            elapsed_ms=0,
        )
        filled = store.collector_status(installed=True, level_ok=True)
        assert filled.web_rows == 1
        assert filled.last_row_at is not None


class TestDenials:
    def test_empty_target_is_never_approvable(self, store: StatusStore) -> None:
        job = _add_job(store.path)
        store.record_denials(
            run_id="run_1",
            job_id=job,
            entries=[{"tool": "bash", "target": "", "description": "bash"}],
        )
        rows = store.list_unresolved(job)
        assert len(rows) == 1
        assert rows[0].approvable is False

    def test_schema_rejects_approvable_without_target(self, store: StatusStore) -> None:
        """库层也要挡：空目标在匹配语义里等于"这个工具此后一律放行"。"""
        job = _add_job(store.path)
        with pytest.raises(sqlite3.IntegrityError):
            store._open().execute(
                "INSERT INTO job_denials (id, run_id, job_id, tool, target, description, "
                "approvable, created_at) VALUES ('x','r',?,'write','','d',1,'now')",
                (job,),
            )

    def test_duplicate_tool_and_target_collapses_to_one(self, store: StatusStore) -> None:
        job = _add_job(store.path)
        inserted = store.record_denials(
            run_id="run_1",
            job_id=job,
            entries=[
                {"tool": "write", "target": "/a.md", "description": "write path=/a.md"},
                {"tool": "write", "target": "/a.md", "description": "write path=/a.md"},
            ],
        )
        assert inserted == 1
        assert len(store.list_unresolved(job)) == 1

    def test_second_call_for_same_run_is_noop(self, store: StatusStore) -> None:
        job = _add_job(store.path)
        entry = {"tool": "write", "target": "/a.md", "description": "write"}
        store.record_denials(run_id="run_1", job_id=job, entries=[entry])
        assert store.record_denials(run_id="run_1", job_id=job, entries=[entry]) == 0
        assert len(store.list_unresolved(job)) == 1

    def test_unresolved_spans_all_runs_of_the_job(self, store: StatusStore) -> None:
        """只列最新一次运行的条目，会让更早的条目永远清不掉。"""
        job = _add_job(store.path)
        store.record_denials(
            run_id="run_1", job_id=job, entries=[{"tool": "bash", "target": "ls", "description": ""}]
        )
        store.record_denials(
            run_id="run_2", job_id=job, entries=[{"tool": "write", "target": "/b", "description": ""}]
        )
        assert {d.run_id for d in store.list_unresolved(job)} == {"run_1", "run_2"}

    def test_resolve_is_idempotent(self, store: StatusStore) -> None:
        job = _add_job(store.path)
        store.record_denials(
            run_id="run_1", job_id=job, entries=[{"tool": "bash", "target": "ls", "description": ""}]
        )
        denial = store.list_unresolved(job)[0]
        assert store.resolve(denial.id, "approved") is True
        assert store.resolve(denial.id, "approved") is False
        assert store.list_unresolved(job) == []

    def test_resolve_rejects_second_different_resolution(self, store: StatusStore) -> None:
        job = _add_job(store.path)
        store.record_denials(
            run_id="run_1", job_id=job, entries=[{"tool": "bash", "target": "ls", "description": ""}]
        )
        denial = store.list_unresolved(job)[0]
        store.resolve(denial.id, "approved")
        assert store.resolve(denial.id, "rejected") is False
        assert store.get_denial(denial.id).resolution == "approved"  # type: ignore[union-attr]

    def test_denials_cascade_with_job(self, store: StatusStore) -> None:
        from opensteward.scheduling.store import SchedulingStore

        job = _add_job(store.path)
        store.record_denials(
            run_id="run_1", job_id=job, entries=[{"tool": "bash", "target": "ls", "description": ""}]
        )
        SchedulingStore(store.path).delete_job(job)
        store.close()
        fresh = StatusStore(store.path)
        assert fresh.list_unresolved(job) == []

    def test_meta_chars_in_target_round_trip(self, store: StatusStore) -> None:
        """目标常是命令或路径，里面的引号与百分号不许被当成通配。"""
        job = _add_job(store.path)
        target = "echo \"100%\" && ls 'a b'"
        store.record_denials(
            run_id="run_1", job_id=job, entries=[{"tool": "bash", "target": target, "description": ""}]
        )
        assert store.list_unresolved(job)[0].target == target

    def test_init_is_idempotent(self, store: StatusStore) -> None:
        store.init()
        store.init()
        assert store.list_unresolved("nope") == []
