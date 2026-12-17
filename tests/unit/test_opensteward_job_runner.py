"""任务执行器：在自己的会话里跑一次，写运行历史，只把结论交出去。

三个决定性的细节都有对应断言：

- 会话键用 `web:{owner}:cron:{job}`。裸 `cron:` 前缀在 `memory_scope_of` 里落进 `legacy`，
  任务就读不到用户记忆——"每天早上看我关心的事"会退化成一张白纸。
- 只返回 `Done.final_message`。过程（工具调用、重试、失败）留在任务会话里，
  往用户主会话灌过程会让通知变成噪音。
- 审批拒绝不算"运行失败"，而是 `needs_approval`：它需要用户点一下，不是需要修 bug。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from opensteward.scheduling.runner import JobRunner, cron_session_id


class FakeRunResult:
    def __init__(self, final_text: str, terminated_by: str = "done") -> None:
        self.final_text = final_text
        self.terminated_by = terminated_by
        self.iterations = 1


class FakeEngine:
    def __init__(self, result: FakeRunResult | Exception) -> None:
        self._result = result
        self.calls: list[tuple[str, Any]] = []

    async def run(self, request: Any, deps: Any, *, tool_workspace_path: Any) -> FakeRunResult:
        self.calls.append((request.session_id, deps))
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


@dataclass
class _Job:
    id: str
    user_id: str
    prompt: str
    deliver_to: str = "web:admin:main"
    preauth: list[dict[str, str]] | None = None


def _runner(tmp_path, engine: FakeEngine, store) -> JobRunner:
    return JobRunner(
        store=store,
        engine=engine,
        deps=object(),
        workspace_root=tmp_path,
        gated_tools=["bash", "write", "edit"],
    )


@pytest.fixture
def store(tmp_path):
    from opensteward.scheduling.store import SchedulingStore

    s = SchedulingStore(tmp_path / "opensteward.db")
    s.init()
    return s


def test_session_id_is_owner_scoped() -> None:
    """`web:` 前缀不是装饰：它决定任务能不能读到用户记忆。"""
    assert cron_session_id("admin", "job_1") == "web:admin:cron:job_1"


def test_run_returns_final_text_only(tmp_path, store) -> None:
    engine = FakeEngine(FakeRunResult("今天 3 个会，10 点那个要准备材料"))
    job_id = store.add_job(
        user_id="admin",
        prompt="看我今天的日程",
        schedule_kind="every",
        schedule_value="1h",
        timezone="Asia/Shanghai",
        deliver_to="web:admin:main",
        preauth=[],
    )
    job = store.get_job(job_id)

    outcome = _runner(tmp_path, engine, store).run_sync(job)

    assert outcome.conclusion == "今天 3 个会，10 点那个要准备材料"
    assert outcome.status == "ok"
    assert engine.calls[0][0] == cron_session_id("admin", job_id)


def test_failure_is_recorded_with_reason(tmp_path, store) -> None:
    engine = FakeEngine(RuntimeError("模型网关 502"))
    job_id = store.add_job(
        user_id="admin",
        prompt="p",
        schedule_kind="every",
        schedule_value="1h",
        timezone="UTC",
        deliver_to="web:admin:main",
        preauth=[],
    )

    outcome = _runner(tmp_path, engine, store).run_sync(store.get_job(job_id))

    runs = store.list_runs(job_id)
    assert outcome.status == "failed"
    assert runs[0].status == "failed"
    assert "502" in (runs[0].error or ""), "失败原因要能查到，不能只留一句'出错了'"


def test_denied_action_becomes_needs_approval(tmp_path, store) -> None:
    """审批未命中不是 bug，是需要用户点一下。"""
    engine = FakeEngine(FakeRunResult("", terminated_by="approval_denied"))
    job_id = store.add_job(
        user_id="admin",
        prompt="p",
        schedule_kind="every",
        schedule_value="1h",
        timezone="UTC",
        deliver_to="web:admin:main",
        preauth=[],
    )

    outcome = _runner(tmp_path, engine, store).run_sync(store.get_job(job_id))

    assert outcome.status == "needs_approval"
    assert store.list_runs(job_id)[0].status == "needs_approval"


def test_second_run_reuses_the_same_session(tmp_path, store) -> None:
    engine = FakeEngine(FakeRunResult("ok"))
    job_id = store.add_job(
        user_id="admin",
        prompt="p",
        schedule_kind="every",
        schedule_value="1h",
        timezone="UTC",
        deliver_to="web:admin:main",
        preauth=[],
    )
    runner = _runner(tmp_path, engine, store)

    runner.run_sync(store.get_job(job_id))
    runner.run_sync(store.get_job(job_id))

    assert engine.calls[0][0] == engine.calls[1][0], "任务要有连续性，不能每次换会话"


def test_preauth_is_passed_to_the_hook(tmp_path, store) -> None:
    engine = FakeEngine(FakeRunResult("ok"))
    job_id = store.add_job(
        user_id="admin",
        prompt="p",
        schedule_kind="every",
        schedule_value="1h",
        timezone="UTC",
        deliver_to="web:admin:main",
        preauth=[{"tool": "bash", "target": "mico auth status"}],
    )

    runner = _runner(tmp_path, engine, store)
    runner.run_sync(store.get_job(job_id))

    # 引擎拿到的是替换过钩子的 deps；这里断言构造钩子时用上了任务里的预授权
    assert runner.last_preauth == [{"tool": "bash", "target": "mico auth status"}]
