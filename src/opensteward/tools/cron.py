"""十个定时工具：模型操作任务的唯一入口。

几条取舍：

- `cron_add` 的 `schedule` 是一句人话式的 `"daily 07:30"` / `"every 1h"` / `"once <ISO>"`，
  而不是五段式 cron。用户说的是"每天早上七点半"，模型照着写，省一次翻译。
- 运行历史与状态优先于调度表：用户问"跑了吗"，答案来自 `cron_runs`；问"为什么停了"，
  答案来自 `status` + 最近一次的 error。
- 非本人任务一律按"不存在"回答，不区分"没权限"。区分了等于承认它存在。
"""

from __future__ import annotations

from datetime import UTC, datetime, tzinfo
from typing import Any

from opensteward.scheduling.schedule import (
    DEFAULT_TIMEZONE,
    ScheduleError,
    next_due,
    parse_schedule,
    resume_due,
)
from opensteward.scheduling.store import CronJob, SchedulingStore
from zeyi.core.agent.tools.registry import ToolContext, error_result, text_result
from zeyi.models import ToolResult

_SCHEDULE_HELP = (
    "调度要写成三种形式之一：`every 30m`（每 30 分钟）、`daily 07:30`（每天该时刻）、"
    "`once 2026-12-06T20:00`（只跑一次）。"
)


def _parse_schedule_text(raw: str) -> tuple[str, str]:
    parts = (raw or "").strip().split(maxsplit=1)
    if len(parts) != 2:
        raise ScheduleError("无法识别调度。" + _SCHEDULE_HELP)
    return parts[0], parts[1].strip()


def _due_of(job_kind: str, value: str, tz_name: str) -> str:
    spec = parse_schedule(job_kind, value, timezone_name=tz_name)
    when = next_due(spec, now=datetime.now(UTC), tz=_tz(tz_name))
    return when.isoformat()


def _tz(name: str) -> tzinfo:
    from zoneinfo import ZoneInfo

    return ZoneInfo(name)


def _parse_preauth(raw: str | list[str] | None) -> list[dict[str, str]]:
    """`bash:mico auth status` → `{"tool": "bash", "target": "mico auth status"}`。

    容忍空目标（`read:` 表示"这个工具本身"），但拒绝 `*`——那不是预授权，是"全部放行"。
    """
    if not raw:
        return []
    items = [raw] if isinstance(raw, str) else list(raw)
    entries: list[dict[str, str]] = []
    for item in items:
        tool, _, target = str(item).partition(":")
        tool = tool.strip()
        if not tool or tool == "*":
            continue
        entries.append({"tool": tool, "target": target.strip()})
    return entries


class _CronTool:
    name = ""
    description = ""
    parameters: dict[str, Any] = {"type": "object", "properties": {}}
    side_effect = False
    tool_class = "read"

    def __init__(self, store: SchedulingStore, *, deliver_to: str | None = None) -> None:
        self._store = store
        self._deliver_to = deliver_to

    def _user_of(self, context: ToolContext) -> str:
        """工具在启动时注册一次、服务所有用户，所以用户只能从调用上下文取。"""
        return str(context.user_id or "")

    def _deliver_target(self, context: ToolContext) -> str:
        if self._deliver_to:
            return self._deliver_to
        return _conversation_of(context.session_id)

    def _owned(self, job_id: str, user_id: str) -> CronJob | None:
        return self._store.get_job_for_user(job_id, user_id)

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.get("_call_id", "")
        job_id = str(args.get("job_id") or "").strip()
        job = self._owned(job_id, self._user_of(context)) if job_id else None
        if job_id and job is None:
            # 别人的任务也走这里：区分"没权限"等于承认它存在。
            return error_result(call_id, f"任务 {job_id} 不存在。用 cron_list 看现有任务。")
        return await self._dispatch(call_id, job, args, context)

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        raise NotImplementedError


class CronAdd(_CronTool):
    name = "cron_add"
    description = (
        "创建一个定时任务：到点在自己的会话里跑一次，结果送到你指定的会话。"
        "这是轮询不是监听——到点看一眼，两次检查之间的变化会漏掉。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "到点要做什么"},
            "schedule": {
                "type": "string",
                "description": "例如 `daily 07:30`、`every 1h`、`once 2026-12-06T20:00`",
            },
            "preauth": {
                "type": "array",
                "items": {"type": "string"},
                "description": "允许后台执行的动作，形如 `bash:mico auth status`（工具:目标）",
            },
            "timezone": {"type": "string", "description": "时区，默认 Asia/Shanghai"},
        },
        "required": ["prompt", "schedule"],
    }
    side_effect = True
    tool_class = "write"

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        prompt = str(args.get("prompt") or "").strip()
        if not prompt:
            return error_result(call_id, "prompt 不能为空：任务要做什么必须写清楚。")
        tz_name = str(args.get("timezone") or DEFAULT_TIMEZONE)
        try:
            kind, value = _parse_schedule_text(str(args.get("schedule") or ""))
            due = _due_of(kind, value, tz_name)
        except ScheduleError as exc:
            return error_result(call_id, f"{exc}\n{_SCHEDULE_HELP}")

        job_id = self._store.add_job(
            user_id=self._user_of(context),
            prompt=prompt,
            schedule_kind=kind,
            schedule_value=value,
            timezone=tz_name,
            deliver_to=self._deliver_target(context),
            preauth=_parse_preauth(args.get("preauth")),
        )
        self._store.set_next_due(job_id, due)
        return text_result(
            call_id,
            f"已创建任务 {job_id}，下次在 {due} 运行。结果会送到这个会话；"
            "到点时即使你没开着页面，回来也能看到。",
        )


class CronList(_CronTool):
    name = "cron_list"
    description = "列出你自己的定时任务：ID、调度、状态、下次运行时间。"

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        jobs = self._store.list_jobs(self._user_of(context))
        if not jobs:
            return text_result(call_id, "还没有定时任务。用 cron_add 创建一个。")
        lines = []
        for j in jobs:
            lines.append(
                f"- {j.id}｜{j.schedule_kind} {j.schedule_value}｜{j.status}｜"
                f"下次：{j.next_due_at or '未安排'}｜{j.prompt[:40]}"
            )
        return text_result(call_id, "\n".join(lines))


class CronView(_CronTool):
    name = "cron_view"
    description = "看一个任务的详情：正文、调度、状态、下次运行、预授权。"
    parameters = {
        "type": "object",
        "properties": {"job_id": {"type": "string"}},
        "required": ["job_id"],
    }

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        assert job is not None
        preauth = "、".join(f"{p['tool']}:{p['target']}" for p in job.preauth) or "无"
        lines = [
            f"任务 {job.id}",
            f"正文：{job.prompt}",
            f"调度：{job.schedule_kind} {job.schedule_value}（{job.timezone}）",
            f"状态：{_status_text(job.status)}",
            f"下次运行：{job.next_due_at or '未安排'}",
            f"投递到：{job.deliver_to}",
            f"预授权：{preauth}",
        ]
        runs = self._store.list_runs(job.id, limit=1)
        if runs and runs[0].error:
            lines.append(f"最近一次异常：{runs[0].error}")
        return text_result(call_id, "\n".join(lines))


class CronUpdate(_CronTool):
    name = "cron_update"
    description = "改任务的正文、调度或预授权。任务 ID 不变。"
    parameters = {
        "type": "object",
        "properties": {
            "job_id": {"type": "string"},
            "prompt": {"type": "string"},
            "schedule": {"type": "string"},
            "preauth": {"type": "array", "items": {"type": "string"}},
            "timezone": {"type": "string"},
        },
        "required": ["job_id"],
    }
    side_effect = True
    tool_class = "write"

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        assert job is not None
        updates: dict[str, Any] = {}
        if args.get("prompt"):
            updates["prompt"] = str(args["prompt"])
        if args.get("preauth") is not None:
            updates["preauth"] = _parse_preauth(args.get("preauth"))
        tz_name = str(args.get("timezone") or job.timezone)
        if args.get("timezone"):
            updates["timezone"] = tz_name
        kind, value = job.schedule_kind, job.schedule_value
        if args.get("schedule"):
            try:
                kind, value = _parse_schedule_text(str(args["schedule"]))
            except ScheduleError as exc:
                return error_result(call_id, f"{exc}\n{_SCHEDULE_HELP}")
            updates["schedule_kind"] = kind
            updates["schedule_value"] = value
        if updates:
            self._store.update_job(job.id, **updates)
        try:
            due = _due_of(kind, value, tz_name)
            self._store.set_next_due(job.id, due)
        except ScheduleError as exc:
            return error_result(call_id, str(exc))
        return text_result(call_id, f"已更新任务 {job.id}，下次在 {due} 运行。")


class CronRemove(_CronTool):
    name = "cron_remove"
    description = "删除任务。删了之后运行历史也一并消失。"
    parameters = {
        "type": "object",
        "properties": {"job_id": {"type": "string"}},
        "required": ["job_id"],
    }
    side_effect = True
    tool_class = "write"

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        assert job is not None
        self._store.delete_job(job.id)
        return text_result(call_id, f"已删除任务 {job.id}。")


class CronRun(_CronTool):
    name = "cron_run"
    description = "立刻跑一次任务（不改原调度）。"
    parameters = {
        "type": "object",
        "properties": {"job_id": {"type": "string"}},
        "required": ["job_id"],
    }
    side_effect = True
    tool_class = "write"

    def __init__(
        self,
        store: SchedulingStore,
        *,
        deliver_to: str | None = None,
        runner: Any = None,
    ) -> None:
        super().__init__(store, deliver_to=deliver_to)
        self._runner = runner

    def _executor(self) -> Any:
        """执行器是后建的：注册工具时它还不存在，所以每次用时才取。"""
        return self._runner() if callable(self._runner) else self._runner

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        assert job is not None
        runner = self._executor()
        if runner is None:
            return error_result(call_id, "当前没有可用的执行器，无法立即运行。")
        # 走与调度器同一条"运行并处置结果"的路径。直接 `runner.run` 的话，
        # 需要审批时不会暂停任务——被拒动作写进去了、待批列表却看不到它，
        # 任务再也回不到活动。
        run_now = getattr(runner, "run_job_now", None)
        if callable(run_now):
            # 用户当场发起的这次：结论回到当前对话，不再往投递目标发一遍。
            outcome = await run_now(job, deliver=False)
        else:
            outcome = await runner.run(job)
        return text_result(
            call_id,
            f"已运行一次（{outcome.status}）。\n{outcome.conclusion or '（没有产出结论）'}",
        )


class CronRuns(_CronTool):
    name = "cron_runs"
    description = "看任务的运行历史：每次的状态、结论摘要、失败原因。这是判断'跑没跑'的依据。"
    parameters = {
        "type": "object",
        "properties": {"job_id": {"type": "string"}, "limit": {"type": "integer"}},
        "required": ["job_id"],
    }

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        assert job is not None
        limit = int(args.get("limit") or 10)
        runs = self._store.list_runs(job.id, limit=limit)
        if not runs:
            return text_result(call_id, f"任务 {job.id} 还没有运行过。")
        lines = []
        for r in runs:
            parts = [f"- {r.started_at}｜{r.status}"]
            if r.summary:
                parts.append(f"结论：{r.summary[:80]}")
            if r.error:
                parts.append(f"原因：{r.error}")
            lines.append("｜".join(parts))
        return text_result(call_id, "\n".join(lines))


class CronStatus(_CronTool):
    name = "cron_status"
    description = "总体状态：有几个任务、哪些暂停了、为什么暂停。"

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        jobs = self._store.list_jobs(self._user_of(context))
        if not jobs:
            return text_result(call_id, "还没有定时任务。")
        by_status: dict[str, int] = {}
        paused: list[str] = []
        for j in jobs:
            by_status[j.status] = by_status.get(j.status, 0) + 1
            if j.status == "paused":
                runs = self._store.list_runs(j.id, limit=1)
                why = runs[0].error if runs and runs[0].error else "未记录原因"
                paused.append(f"- {j.id}：{why}")
        summary = "，".join(f"{k} {v}" for k, v in sorted(by_status.items()))
        text = f"共 {len(jobs)} 个任务（{summary}）。"
        if paused:
            text += "\n暂停的任务：\n" + "\n".join(paused)
        return text_result(call_id, text)


class CronPause(_CronTool):
    name = "cron_pause"
    description = "暂停任务：不再到期，历史保留。"
    parameters = {
        "type": "object",
        "properties": {"job_id": {"type": "string"}},
        "required": ["job_id"],
    }
    side_effect = True
    tool_class = "write"

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        assert job is not None
        self._store.set_status(job.id, "paused")
        self._store.set_next_due(job.id, None)
        return text_result(call_id, f"已暂停任务 {job.id}。用 cron_resume 恢复。")


class CronResume(_CronTool):
    name = "cron_resume"
    description = "恢复任务：按原调度重新计算下次运行时间。"
    parameters = {
        "type": "object",
        "properties": {"job_id": {"type": "string"}},
        "required": ["job_id"],
    }
    side_effect = True
    tool_class = "write"

    async def _dispatch(
        self, call_id: str, job: CronJob | None, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        assert job is not None
        try:
            due = resume_due(
                job.schedule_kind, job.schedule_value, job.timezone
            )
        except ScheduleError as exc:
            return error_result(call_id, str(exc))
        self._store.set_status(job.id, "active")
        self._store.set_next_due(job.id, due)
        if due is None:
            # 一次性任务已经过期：把它算成"立刻跑"等于凭空复活。
            self._store.set_status(job.id, "done")
            return text_result(
                call_id, f"任务 {job.id} 是一次性任务，时刻已过，不会再运行（已标记为完成）。"
            )
        return text_result(call_id, f"已恢复任务 {job.id}，下次在 {due} 运行。")


def _conversation_of(session_id: str) -> str:
    """会话键 `web:{user}:{conv}` → 投递目标 `web:{user}:{conv}`。

    任务建在哪个会话里，结果就回哪个会话；拿不到会话键时退回到主会话。
    """
    if not session_id:
        return "web:main:main"
    if session_id.startswith("web:"):
        return session_id
    return f"web:{session_id}:main"


def _status_text(status: str) -> str:
    return {
        "active": "运行中",
        "paused": "暂停（用 cron_view 看原因）",
        "done": "已完成",
        "failed": "上次失败",
    }.get(status, status)


def build_cron_tools(
    store: SchedulingStore,
    *,
    deliver_to: str | None = None,
    runner: Any = None,
) -> list[_CronTool]:
    """装配十个工具。用户身份在 `execute` 时从上下文取，所以注册一次即可服务所有用户。"""
    return [
        CronAdd(store, deliver_to=deliver_to),
        CronList(store, deliver_to=deliver_to),
        CronView(store, deliver_to=deliver_to),
        CronUpdate(store, deliver_to=deliver_to),
        CronRemove(store, deliver_to=deliver_to),
        CronRun(store, deliver_to=deliver_to, runner=runner),
        CronRuns(store, deliver_to=deliver_to),
        CronStatus(store, deliver_to=deliver_to),
        CronPause(store, deliver_to=deliver_to),
        CronResume(store, deliver_to=deliver_to),
    ]
