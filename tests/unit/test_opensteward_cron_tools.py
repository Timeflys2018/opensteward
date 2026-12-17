"""十个定时工具：模型操作任务的唯一入口。

这几条断言对应"用户会真的问出口"的几个问题：任务建了吗（稳定 ID）、
上次跑了吗（运行历史）、为什么停了（状态原因）、别人的任务能不能碰（隔离）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from opensteward.scheduling.store import SchedulingStore
from opensteward.tools.cron import build_cron_tools


class _Ctx:
    """工具在 execute 时从上下文取用户，所以替身要带上这两个字段。"""

    def __init__(self, user_id: str = "admin") -> None:
        self.user_id = user_id
        self.session_id = f"web:{user_id}:main"


@pytest.fixture
def store(tmp_path: Path) -> SchedulingStore:
    s = SchedulingStore(tmp_path / "opensteward.db")
    s.init()
    return s


def _job_id_of(text: str) -> str:
    """从工具返回的人话里取 ID；ID 后面紧跟中文标点，不能用空白切。"""
    import re

    match = re.search(r"job_[0-9a-f]{12}", text)
    assert match, f"返回里没有任务 ID：{text}"
    return match.group(0)


def _tools(store: SchedulingStore, *, user_id: str = "admin") -> dict:
    return {t.name: t for t in build_cron_tools(store, deliver_to="web:admin:main")}


async def _call(tools: dict, name: str, **args):
    tool = tools[name]
    result = await tool.execute({"_call_id": "c1", **args}, _Ctx())
    return result.content[0].text if hasattr(result.content[0], "text") else str(result)


class TestAdd:
    @pytest.mark.asyncio
    async def test_add_returns_stable_id(self, store: SchedulingStore) -> None:
        tools = _tools(store)

        text = await _call(tools, "cron_add", prompt="看日程", schedule="daily 07:30")

        job_id = _job_id_of(text)
        job = store.get_job(job_id)
        assert job is not None
        assert job.prompt == "看日程"
        assert job.deliver_to == "web:admin:main"

    @pytest.mark.asyncio
    async def test_add_records_preauth(self, store: SchedulingStore) -> None:
        tools = _tools(store)

        text = await _call(
            tools, "cron_add", prompt="查 mico", schedule="every 1h", preauth="bash:mico auth status"
        )

        job_id = _job_id_of(text)
        job = store.get_job(job_id)
        assert job is not None
        assert job.preauth == [{"tool": "bash", "target": "mico auth status"}]

    @pytest.mark.asyncio
    async def test_add_rejects_bad_schedule(self, store: SchedulingStore) -> None:
        tools = _tools(store)

        text = await _call(tools, "cron_add", prompt="p", schedule="每五分钟")

        assert "无法识别" in text or "写成" in text
        assert store.list_jobs("admin") == []


class TestListAndView:
    @pytest.mark.asyncio
    async def test_list_only_shows_own_jobs(self, store: SchedulingStore) -> None:
        store.add_job(
            user_id="other",
            prompt="别人的任务",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:other:main",
            preauth=[],
        )
        tools = _tools(store)

        text = await _call(tools, "cron_list")

        assert "别人的任务" not in text

    @pytest.mark.asyncio
    async def test_view_shows_reason_when_paused(self, store: SchedulingStore) -> None:
        job_id = store.add_job(
            user_id="admin",
            prompt="看群消息",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        store.set_status(job_id, "paused")
        store.update_job(job_id, next_due_at=None)
        store.start_run(job_id)
        tools = _tools(store)

        text = await _call(tools, "cron_view", job_id=job_id)

        assert "看群消息" in text
        assert "暂停" in text

    @pytest.mark.asyncio
    async def test_view_unknown_is_explicit(self, store: SchedulingStore) -> None:
        tools = _tools(store)

        text = await _call(tools, "cron_view", job_id="job_nope")

        assert "不存在" in text

    @pytest.mark.asyncio
    async def test_view_rejects_other_users_job(self, store: SchedulingStore) -> None:
        job_id = store.add_job(
            user_id="other",
            prompt="别人的",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:other:main",
            preauth=[],
        )
        tools = _tools(store)

        text = await _call(tools, "cron_view", job_id=job_id)

        assert "不存在" in text


class TestUpdateRemove:
    @pytest.mark.asyncio
    async def test_update_keeps_id(self, store: SchedulingStore) -> None:
        job_id = store.add_job(
            user_id="admin",
            prompt="旧正文",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        tools = _tools(store)

        await _call(tools, "cron_update", job_id=job_id, prompt="新正文")

        job = store.get_job(job_id)
        assert job is not None
        assert job.id == job_id
        assert job.prompt == "新正文"

    @pytest.mark.asyncio
    async def test_remove_then_view_says_gone(self, store: SchedulingStore) -> None:
        job_id = store.add_job(
            user_id="admin",
            prompt="p",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        tools = _tools(store)

        await _call(tools, "cron_remove", job_id=job_id)
        text = await _call(tools, "cron_view", job_id=job_id)

        assert "不存在" in text


class TestRunsAndStatus:
    @pytest.mark.asyncio
    async def test_runs_are_newest_first_with_status(self, store: SchedulingStore) -> None:
        job_id = store.add_job(
            user_id="admin",
            prompt="p",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        first = store.start_run(job_id)
        store.finish_run(first, status="ok", summary="没变化")
        second = store.start_run(job_id)
        store.finish_run(second, status="failed", error="连接器不可用")
        tools = _tools(store)

        text = await _call(tools, "cron_runs", job_id=job_id)

        assert text.index("failed") < text.index("ok"), "最新一条要在前面"
        assert "连接器不可用" in text

    @pytest.mark.asyncio
    async def test_status_explains_pause(self, store: SchedulingStore) -> None:
        job_id = store.add_job(
            user_id="admin",
            prompt="p",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        store.set_status(job_id, "paused")
        tools = _tools(store)

        text = await _call(tools, "cron_status")

        assert "暂停" in text

    @pytest.mark.asyncio
    async def test_pause_and_resume_change_due(self, store: SchedulingStore) -> None:
        job_id = store.add_job(
            user_id="admin",
            prompt="p",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        tools = _tools(store)

        await _call(tools, "cron_pause", job_id=job_id)
        assert store.get_job(job_id).status == "paused"  # type: ignore[union-attr]

        await _call(tools, "cron_resume", job_id=job_id)
        job = store.get_job(job_id)
        assert job is not None
        assert job.status == "active"
        assert job.next_due_at is not None

    @pytest.mark.asyncio
    async def test_resume_expired_once_marks_done_instead_of_running_now(
        self, store: SchedulingStore
    ) -> None:
        """一次性任务的时刻已过时，恢复不该把它算成"立刻跑"。

        过去的时刻会让 `due_jobs` 立刻选中它——那不是恢复，是凭空复活一次。
        """
        job_id = store.add_job(
            user_id="admin",
            prompt="p",
            schedule_kind="once",
            schedule_value="2020-01-01T00:00:00",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        store.set_status(job_id, "paused")
        tools = _tools(store)

        text = await _call(tools, "cron_resume", job_id=job_id)

        job = store.get_job(job_id)
        assert job is not None
        assert job.status == "done"
        assert "不会再运行" in text
        assert job.next_due_at is None


class TestLateBinding:
    """执行器在工具注册之后才创建，所以必须**晚绑定**。

    真机发现：`cron_run` 永远回"当前没有可用的执行器"。工具在 registrar 里构造，
    那一刻 `runner` 还是 None，之后被赋值的对象它看不到——和"先注册后 bind_tools"
    是同一类顺序陷阱。
    """

    @pytest.mark.asyncio
    async def test_runner_is_resolved_at_execute_time(self, store: SchedulingStore) -> None:
        holder: dict[str, object] = {"runner": None}

        class FakeRunner:
            async def run(self, job):  # noqa: ANN001, ANN202
                from opensteward.scheduling.runner import RunOutcome

                return RunOutcome(
                    status="ok", conclusion="补跑成功", run_id="run_1", approval_needed=[]
                )

        job_id = store.add_job(
            user_id="admin",
            prompt="p",
            schedule_kind="every",
            schedule_value="1h",
            timezone="UTC",
            deliver_to="web:admin:main",
            preauth=[],
        )
        tools = {
            t.name: t
            for t in build_cron_tools(store, deliver_to="web:admin:main", runner=lambda: holder["runner"])
        }
        holder["runner"] = FakeRunner()

        text = await _call(tools, "cron_run", job_id=job_id)

        assert "补跑成功" in text, "执行器是后创建的，工具必须在使用时取它"
