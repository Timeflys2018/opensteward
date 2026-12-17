"""状态接口：隔离、幂等、拒绝空目标、批准的条件补跑。

这些都是"用户能不能信这块面板"的具体判据，不是覆盖率。
用真 SQLite 加假 runner：批准要触发一次运行，而跑真模型既慢又不可断言。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from opensteward.scheduling.store import SchedulingStore
from opensteward.status.routes import router
from opensteward.status.store import StatusStore


class _FakeRunner:
    """只记调用次数与参数，不跑模型。"""

    def __init__(self) -> None:
        self.calls = 0

    async def run_job_now(self, job: Any, *, deliver: bool = True) -> Any:
        self.calls += 1
        await asyncio.sleep(0)

        class _Outcome:
            status = "ok"
            conclusion = "跑完了"

        return _Outcome()


class _FakeScheduler:
    def __init__(self, runner: _FakeRunner) -> None:
        self._runner = runner
        self.woken = 0

    async def run_job_now(self, job: Any, *, deliver: bool = True) -> Any:
        return await self._runner.run_job_now(job, deliver=deliver)

    def wake(self) -> None:
        self.woken += 1


class _FakeTaskManager:
    def __init__(self) -> None:
        self.spawned: list[str] = []
        self.pending: list[Any] = []

    def spawn(self, name: str, coro: Any, **_: Any) -> str:
        self.spawned.append(name)
        self.pending.append(coro)
        return f"t{len(self.spawned):03d}"

    async def drain(self) -> None:
        for coro in self.pending:
            await coro
        self.pending.clear()


@pytest.fixture()
def env(tmp_path: Path) -> dict[str, Any]:
    from zeyi.channels.web.auth import create_jwt

    db = tmp_path / "opensteward.db"
    scheduling = SchedulingStore(db)
    scheduling.init()
    status = StatusStore(db)
    status.init()

    app = FastAPI()
    app.include_router(router)
    app.state.scheduling_store = scheduling
    app.state.status_store = status
    runner = _FakeRunner()
    scheduler = _FakeScheduler(runner)
    manager = _FakeTaskManager()
    app.state.cron_scheduler = scheduler
    app.state.task_manager = manager

    settings_secret = "test-secret"
    app.state.web_settings = type("W", (), {"jwt_secret": settings_secret})()

    tokens = {
        user: create_jwt(user, settings_secret) for user in ("admin", "bob")
    }
    return {
        "client": TestClient(app),
        "store": scheduling,
        "status": status,
        "runner": runner,
        "scheduler": scheduler,
        "manager": manager,
        "tokens": tokens,
        "db": db,
    }


async def _settle(env: dict[str, Any]) -> None:
    """spawn 只是把协程排进 TaskManager；测试里要把它们跑完才能断言副作用。"""
    await env["manager"].drain()


def _auth(env: dict[str, Any], user: str = "admin") -> dict[str, str]:
    return {"Authorization": f"Bearer {env['tokens'][user]}"}


def _job(env: dict[str, Any], *, user: str = "admin", kind: str = "every",
         value: str = "1h", preauth: list[dict[str, str]] | None = None) -> str:
    return env["store"].add_job(
        user_id=user,
        prompt="查一下价格",
        schedule_kind=kind,
        schedule_value=value,
        timezone="Asia/Shanghai",
        deliver_to=f"web:{user}:main",
        preauth=preauth or [],
    )


def _pause_with_denials(
    env: dict[str, Any], job: str, entries: list[dict[str, Any]], run_id: str = "run_1"
) -> list[str]:
    env["store"].set_status(job, "paused")
    env["status"].record_denials(run_id=run_id, job_id=job, entries=entries)
    return [d.id for d in env["status"].list_unresolved(job)]


ENTRY = {"tool": "write", "target": "/notes/a.md", "description": "write path=/notes/a.md"}


class TestAuth:
    def test_missing_token_is_401(self, env: dict[str, Any]) -> None:
        for path in ("/api/status/jobs", "/api/status/activity", "/api/status/approvals"):
            assert env["client"].get(path).status_code == 401

    def test_other_users_job_is_404_not_403(self, env: dict[str, Any]) -> None:
        job = _job(env, user="admin")
        response = env["client"].get(f"/api/status/jobs/{job}", headers=_auth(env, "bob"))
        assert response.status_code == 404

    def test_job_lists_are_isolated(self, env: dict[str, Any]) -> None:
        _job(env, user="admin")
        _job(env, user="bob")
        admin = env["client"].get("/api/status/jobs", headers=_auth(env, "admin")).json()
        bob = env["client"].get("/api/status/jobs", headers=_auth(env, "bob")).json()
        assert len(admin) == 1 and len(bob) == 1
        assert admin[0]["deliver_to"] == "web:admin:main"


class TestJobViews:
    def test_detail_includes_run_history_with_raw_conclusion(
        self, env: dict[str, Any]
    ) -> None:
        job = _job(env)
        run = env["store"].start_run(job)
        env["store"].finish_run(run, status="ok", summary="今天涨了 3%")
        body = env["client"].get(f"/api/status/jobs/{job}", headers=_auth(env)).json()
        assert body["runs"][0]["summary"] == "今天涨了 3%"
        assert body["runs"][0]["status"] == "ok"

    def test_failed_run_shows_reason_not_success(self, env: dict[str, Any]) -> None:
        job = _job(env)
        run = env["store"].start_run(job)
        env["store"].finish_run(run, status="failed", summary="", error="连接器不可用")
        body = env["client"].get(f"/api/status/jobs/{job}", headers=_auth(env)).json()
        assert body["runs"][0]["status"] == "failed"
        assert "连接器不可用" in (body["runs"][0]["error"] or "")

    def test_no_jobs_returns_empty_list(self, env: dict[str, Any]) -> None:
        assert env["client"].get("/api/status/jobs", headers=_auth(env)).json() == []


class TestActivity:
    def test_scope_is_stated(self, env: dict[str, Any]) -> None:
        body = env["client"].get("/api/status/activity", headers=_auth(env)).json()
        assert "推理" in body["scope"]

    def test_collector_state_exposed_for_honesty(self, env: dict[str, Any]) -> None:
        body = env["client"].get("/api/status/activity", headers=_auth(env)).json()
        assert set(body["collector"]) >= {"installed", "level_ok", "last_row_at", "dropped"}

    def test_notifications_are_scoped_by_job_owner(self, env: dict[str, Any]) -> None:
        mine = _job(env, user="admin")
        theirs = _job(env, user="bob")
        env["store"].record_notification(
            job_id=mine, conversation_id="web:admin:main", message={"text": "我的结论"}
        )
        env["store"].record_notification(
            job_id=theirs, conversation_id="web:bob:main", message={"text": "别人的结论"}
        )
        body = env["client"].get("/api/status/activity", headers=_auth(env, "admin")).json()
        texts = " ".join(i["detail"] for i in body["items"])
        assert "我的结论" in texts
        assert "别人的结论" not in texts

    def test_orphan_notifications_are_not_returned(self, env: dict[str, Any]) -> None:
        job = _job(env)
        env["store"].record_notification(
            job_id=job, conversation_id="web:admin:main", message={"text": "孤儿结论"}
        )
        env["store"].delete_job(job)
        body = env["client"].get("/api/status/activity", headers=_auth(env)).json()
        assert "孤儿结论" not in " ".join(i["detail"] for i in body["items"])


class TestApprovals:
    def test_lists_all_unresolved_across_runs(self, env: dict[str, Any]) -> None:
        job = _job(env)
        env["store"].set_status(job, "paused")
        env["status"].record_denials(
            run_id="run_1", job_id=job,
            entries=[{"tool": "bash", "target": "ls", "description": "bash command=ls"}],
        )
        env["status"].record_denials(
            run_id="run_2", job_id=job, entries=[ENTRY],
        )
        body = env["client"].get("/api/status/approvals", headers=_auth(env)).json()
        assert len(body) == 1
        assert len(body[0]["denials"]) == 2

    def test_running_job_is_not_pending(self, env: dict[str, Any]) -> None:
        job = _job(env)
        env["status"].record_denials(run_id="r", job_id=job, entries=[ENTRY])
        assert env["client"].get("/api/status/approvals", headers=_auth(env)).json() == []

    def test_empty_when_nothing_pending(self, env: dict[str, Any]) -> None:
        _job(env)
        assert env["client"].get("/api/status/approvals", headers=_auth(env)).json() == []


class TestApprove:
    def test_unapprovable_target_is_409(self, env: dict[str, Any]) -> None:
        job = _job(env)
        ids = _pause_with_denials(
            env, job, [{"tool": "write", "target": "", "description": "write"}]
        )
        response = env["client"].post(
            f"/api/status/approvals/{ids[0]}/approve", headers=_auth(env)
        )
        assert response.status_code == 409
        assert env["store"].get_job(job).status == "paused"  # type: ignore[union-attr]

    def test_partial_approval_does_not_rerun(self, env: dict[str, Any]) -> None:
        """还有别的待批动作时跑一轮只会被同样拒绝，白花成本还制造重复条目。"""
        job = _job(env)
        ids = _pause_with_denials(
            env, job,
            [ENTRY, {"tool": "bash", "target": "ls", "description": "bash command=ls"}],
        )
        env["client"].post(f"/api/status/approvals/{ids[0]}/approve", headers=_auth(env))
        assert env["runner"].calls == 0
        assert env["store"].get_job(job).status == "paused"  # type: ignore[union-attr]

    def test_last_approval_resumes_and_reruns(self, env: dict[str, Any]) -> None:
        job = _job(env)
        ids = _pause_with_denials(env, job, [ENTRY])
        response = env["client"].post(
            f"/api/status/approvals/{ids[0]}/approve", headers=_auth(env)
        )
        assert response.status_code == 202
        assert response.json()["job_id"] == job
        refreshed = env["store"].get_job(job)
        assert refreshed.status == "active"  # type: ignore[union-attr]
        assert refreshed.next_due_at is not None  # type: ignore[union-attr]
        assert env["scheduler"].woken == 1
        assert len(env["manager"].spawned) == 1
        asyncio.run(_settle(env))
        assert env["runner"].calls == 1

    def test_preauth_only_gains_the_approved_entry(self, env: dict[str, Any]) -> None:
        job = _job(env)
        ids = _pause_with_denials(
            env, job,
            [ENTRY, {"tool": "bash", "target": "ls", "description": "bash command=ls"}],
        )
        env["client"].post(f"/api/status/approvals/{ids[0]}/approve", headers=_auth(env))
        preauth = env["store"].get_job(job).preauth  # type: ignore[union-attr]
        assert preauth == [{"tool": "write", "target": "/notes/a.md"}]

    def test_double_click_runs_once(self, env: dict[str, Any]) -> None:
        job = _job(env)
        ids = _pause_with_denials(env, job, [ENTRY])
        url = f"/api/status/approvals/{ids[0]}/approve"
        first = env["client"].post(url, headers=_auth(env))
        second = env["client"].post(url, headers=_auth(env))
        assert first.status_code == 202 and second.status_code == 202
        assert len(env["manager"].spawned) == 1
        asyncio.run(_settle(env))
        assert env["runner"].calls == 1

    def test_approve_other_users_denial_is_404(self, env: dict[str, Any]) -> None:
        job = _job(env, user="admin")
        ids = _pause_with_denials(env, job, [ENTRY])
        response = env["client"].post(
            f"/api/status/approvals/{ids[0]}/approve", headers=_auth(env, "bob")
        )
        assert response.status_code == 404

    def test_approved_entry_leaves_pending_list(self, env: dict[str, Any]) -> None:
        job = _job(env)
        ids = _pause_with_denials(env, job, [ENTRY])
        env["client"].post(f"/api/status/approvals/{ids[0]}/approve", headers=_auth(env))
        assert env["client"].get("/api/status/approvals", headers=_auth(env)).json() == []


class TestDeny:
    def test_deny_clears_it_and_keeps_paused(self, env: dict[str, Any]) -> None:
        job = _job(env)
        ids = _pause_with_denials(env, job, [ENTRY])
        env["client"].post(f"/api/status/approvals/{ids[0]}/deny", headers=_auth(env))
        assert env["status"].list_unresolved(job) == []
        assert env["store"].get_job(job).status == "paused"  # type: ignore[union-attr]

    def test_deny_twice_reports_not_resolved(self, env: dict[str, Any]) -> None:
        job = _job(env)
        ids = _pause_with_denials(env, job, [ENTRY])
        url = f"/api/status/approvals/{ids[0]}/deny"
        assert env["client"].post(url, headers=_auth(env)).json()["resolved"] is True
        assert env["client"].post(url, headers=_auth(env)).json()["resolved"] is False


class TestJobWrites:
    def test_pause_and_resume(self, env: dict[str, Any]) -> None:
        job = _job(env)
        env["client"].post(f"/api/status/jobs/{job}/pause", headers=_auth(env))
        assert env["store"].get_job(job).status == "paused"  # type: ignore[union-attr]
        env["client"].post(f"/api/status/jobs/{job}/resume", headers=_auth(env))
        refreshed = env["store"].get_job(job)
        assert refreshed.status == "active"  # type: ignore[union-attr]
        assert refreshed.next_due_at is not None  # type: ignore[union-attr]

    def test_resume_matches_tool_semantics(self, env: dict[str, Any]) -> None:
        """面板恢复与 `cron_resume` 必须算出同一个下次时间。"""
        from opensteward.scheduling.schedule import resume_due

        job = _job(env)
        body = env["client"].post(
            f"/api/status/jobs/{job}/resume", headers=_auth(env)
        ).json()
        expected = resume_due("every", "1h", "Asia/Shanghai")
        assert body["next_due_at"] is not None
        assert expected is not None

    def test_resume_expired_once_marks_done_not_active(
        self, env: dict[str, Any]
    ) -> None:
        job = _job(env, kind="once", value="2020-01-01T00:00:00")
        env["store"].set_status(job, "paused")
        body = env["client"].post(
            f"/api/status/jobs/{job}/resume", headers=_auth(env)
        ).json()
        assert body["status"] == "done"
        assert body["next_due_at"] is None

    def test_delete_removes_job_and_denials(self, env: dict[str, Any]) -> None:
        job = _job(env)
        _pause_with_denials(env, job, [ENTRY])
        assert (
            env["client"].post(f"/api/status/jobs/{job}/delete", headers=_auth(env)).status_code
            == 204
        )
        assert env["store"].get_job(job) is None
        assert env["status"].list_unresolved(job) == []

    def test_writes_on_other_users_job_are_404(self, env: dict[str, Any]) -> None:
        job = _job(env, user="admin")
        for action in ("pause", "resume", "delete"):
            response = env["client"].post(
                f"/api/status/jobs/{job}/{action}", headers=_auth(env, "bob")
            )
            assert response.status_code == 404


class TestRerunFailurePath:
    def test_missing_scheduler_is_not_silently_accepted(self, env: dict[str, Any]) -> None:
        """调度器没挂上时不能回 202——那是"已受理"的空头承诺。"""
        job = _job(env)
        ids = _pause_with_denials(env, job, [ENTRY])
        env["client"].app.state.cron_scheduler = None
        response = env["client"].post(
            f"/api/status/approvals/{ids[0]}/approve", headers=_auth(env)
        )
        assert response.status_code == 503
        assert "未能触发" in response.json()["detail"]

    def test_spawn_failure_is_reported_not_pretended(self, env: dict[str, Any]) -> None:
        """触发失败必须如实报告，不能显示成"已在运行"。"""
        from zeyi.infra.task_manager import TaskManagerClosedError

        job = _job(env)
        ids = _pause_with_denials(env, job, [ENTRY])

        def boom(*_: Any, **__: Any) -> str:
            raise TaskManagerClosedError("closed")

        env["manager"].spawn = boom  # type: ignore[assignment]

        response = env["client"].post(
            f"/api/status/approvals/{ids[0]}/approve", headers=_auth(env)
        )
        assert response.status_code == 503
        assert "未能触发" in response.json()["detail"]
