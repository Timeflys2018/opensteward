"""状态面板的 HTTP 面：把"已经发生的事"交出来。

三个刻意的选择：

- **越权返回 404，不是 403。** 403 等于确认"这个 ID 存在但不是你的"。
- **响应模型逐字段声明，不整对象序列化。** 整对象会把内部字段（比如数据库路径、
  别人的用户 ID）顺手带出去，而这类泄露一旦发生就没人会回头检查。
- **写接口只有四个半。** 暂停、恢复、删除、批准，外加"不批准"。
  没有编辑入口——`cron_update` 已经存在，两个编辑入口必然分歧。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from opensteward.scheduling.schedule import ScheduleError, resume_due
from opensteward.scheduling.store import CronJob, SchedulingStore
from opensteward.status import audit_sink
from opensteward.status.store import StatusStore
from zeyi.channels.web.auth import get_current_user

router = APIRouter(prefix="/api/status", tags=["status"])

#: 批准的四个步骤按任务串行。并发批准各自的条件更新都能赢，
#: 于是会 spawn 两次、并让整块 JSON 的预授权读改写丢掉一条。
_JOB_LOCKS: dict[str, asyncio.Lock] = {}


def _lock_for(job_id: str) -> asyncio.Lock:
    lock = _JOB_LOCKS.get(job_id)
    if lock is None:
        lock = asyncio.Lock()
        _JOB_LOCKS[job_id] = lock
    return lock


class JobSummary(BaseModel):
    id: str
    prompt: str
    schedule: str
    timezone: str
    status: str
    deliver_to: str
    next_due_at: str | None = Field(
        default=None, description="估算值：实际执行可能晚几分钟"
    )
    last_run_status: str | None = None
    last_run_summary: str | None = None
    unresolved: int = 0


class RunView(BaseModel):
    id: str
    started_at: str
    finished_at: str | None
    status: str
    summary: str
    error: str | None


class JobDetail(JobSummary):
    runs: list[RunView] = Field(default_factory=list)
    preauth: list[dict[str, str]] = Field(default_factory=list)


class TimelineItem(BaseModel):
    kind: str
    at: str
    title: str
    detail: str = ""
    status: str = ""
    job_id: str | None = None


class CollectorView(BaseModel):
    installed: bool
    level_ok: bool
    last_row_at: str | None
    web_rows: int
    non_web_rows: int
    dropped: int


class ActivityView(BaseModel):
    items: list[TimelineItem]
    collector: CollectorView
    scope: str


class DenialView(BaseModel):
    id: str
    run_id: str
    tool: str
    target: str
    description: str
    approvable: bool


class PendingView(BaseModel):
    job_id: str
    prompt: str
    deliver_to: str
    denials: list[DenialView]
    preauth: list[dict[str, str]]


class ApproveResponse(BaseModel):
    job_id: str
    accepted_at: str


def _scheduling(request: Request) -> SchedulingStore:
    store: SchedulingStore | None = getattr(request.app.state, "scheduling_store", None)
    if store is None:  # pragma: no cover
        raise HTTPException(status_code=503, detail="调度存储未装配")
    return store


def _status_store(request: Request) -> StatusStore:
    store: StatusStore | None = getattr(request.app.state, "status_store", None)
    if store is None:  # pragma: no cover
        raise HTTPException(status_code=503, detail="状态面板未装配")
    return store


def _describe_schedule(job: CronJob) -> str:
    kind = job.schedule_kind
    if kind == "every":
        return f"每 {job.schedule_value}"
    if kind == "daily":
        return f"每天 {job.schedule_value}"
    return f"一次性：{job.schedule_value}"


def _summary_of(job: CronJob, scheduling: SchedulingStore, status: StatusStore) -> JobSummary:
    runs = scheduling.list_runs(job.id, limit=1)
    last = runs[0] if runs else None
    return JobSummary(
        id=job.id,
        prompt=job.prompt,
        schedule=_describe_schedule(job),
        timezone=job.timezone,
        status=job.status,
        deliver_to=job.deliver_to,
        next_due_at=job.next_due_at,
        last_run_status=last.status if last else None,
        last_run_summary=(last.summary or last.error or "") if last else None,
        unresolved=len(status.list_unresolved(job.id)),
    )


@router.get("/jobs", response_model=list[JobSummary])
async def list_jobs(
    request: Request, user: str = Depends(get_current_user)
) -> list[JobSummary]:
    scheduling = _scheduling(request)
    status = _status_store(request)
    return [_summary_of(j, scheduling, status) for j in scheduling.list_jobs(user)]


@router.get("/jobs/{job_id}", response_model=JobDetail)
async def job_detail(
    job_id: str, request: Request, user: str = Depends(get_current_user)
) -> JobDetail:
    scheduling = _scheduling(request)
    status = _status_store(request)
    job = scheduling.get_job_for_user(job_id, user)
    if job is None:
        # 404 而不是 403：403 等于确认这个 ID 存在。
        raise HTTPException(status_code=404, detail="任务不存在")
    base = _summary_of(job, scheduling, status)
    return JobDetail(
        **base.model_dump(),
        runs=[
            RunView(
                id=r.id,
                started_at=r.started_at,
                finished_at=r.finished_at,
                status=r.status,
                summary=r.summary,
                error=r.error,
            )
            for r in scheduling.list_runs(job.id, limit=20)
        ],
        preauth=list(job.preauth),
    )


@router.get("/activity", response_model=ActivityView)
async def activity(
    request: Request, limit: int = 50, user: str = Depends(get_current_user)
) -> ActivityView:
    scheduling = _scheduling(request)
    status = _status_store(request)

    items: list[TimelineItem] = []
    for run in scheduling.list_recent_runs_for_user(user, limit=limit):
        items.append(
            TimelineItem(
                kind="run",
                at=run.started_at,
                title=f"任务运行 · {run.status}",
                detail=(run.summary or run.error or "").strip()[:400],
                status=run.status,
                job_id=run.job_id,
            )
        )
    for note in scheduling.list_recent_notifications(user, limit=limit):
        items.append(
            TimelineItem(
                kind="notification",
                at=note.created_at,
                title="结论投递到会话",
                detail=str(note.message.get("text") or "")[:400],
                job_id=note.job_id,
            )
        )
    for event in status.list_timeline(user, limit=limit):
        items.append(
            TimelineItem(
                kind="approval",
                at=event.created_at,
                title=f"审批判定 · {event.tool_name}",
                detail=f"{event.decision} by {event.decided_by}",
                status=event.decision,
            )
        )

    items.sort(key=lambda i: i.at, reverse=True)
    return ActivityView(
        items=items[:limit],
        collector=CollectorView(**audit_sink.collector_state(status)),
        scope="这里记录的是后台运行、通知投递与网页前台的审批判定；模型的推理过程不在这里。",
    )


@router.get("/approvals", response_model=list[PendingView])
async def approvals(
    request: Request, user: str = Depends(get_current_user)
) -> list[PendingView]:
    scheduling = _scheduling(request)
    status = _status_store(request)
    out: list[PendingView] = []
    for job in scheduling.list_jobs(user):
        if job.status != "paused":
            continue
        unresolved = status.list_unresolved(job.id)
        if not unresolved:
            continue
        out.append(
            PendingView(
                job_id=job.id,
                prompt=job.prompt,
                deliver_to=job.deliver_to,
                denials=[
                    DenialView(
                        id=d.id,
                        run_id=d.run_id,
                        tool=d.tool,
                        target=d.target,
                        description=d.description,
                        approvable=d.approvable,
                    )
                    for d in unresolved
                ],
                preauth=list(job.preauth),
            )
        )
    return out


async def _pause(job: CronJob, scheduling: SchedulingStore) -> dict[str, Any]:
    scheduling.set_status(job.id, "paused")
    return {"job_id": job.id, "status": "paused"}


async def _resume(job: CronJob, scheduling: SchedulingStore) -> dict[str, Any]:
    try:
        due = resume_due(job.schedule_kind, job.schedule_value, job.timezone)
    except ScheduleError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    scheduling.set_status(job.id, "active")
    scheduling.set_next_due(job.id, due)
    if due is None:
        # 过期的一次性任务：置 done，别留下一个"进行中"却永不再跑的僵尸。
        scheduling.set_status(job.id, "done")
        return {"job_id": job.id, "status": "done", "next_due_at": None}
    return {"job_id": job.id, "status": "active", "next_due_at": due}


@router.post("/jobs/{job_id}/pause")
async def pause_job(
    job_id: str, request: Request, user: str = Depends(get_current_user)
) -> dict[str, Any]:
    scheduling = _scheduling(request)
    job = scheduling.get_job_for_user(job_id, user)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return await _pause(job, scheduling)


@router.post("/jobs/{job_id}/resume")
async def resume_job(
    job_id: str, request: Request, user: str = Depends(get_current_user)
) -> dict[str, Any]:
    scheduling = _scheduling(request)
    job = scheduling.get_job_for_user(job_id, user)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return await _resume(job, scheduling)


@router.post("/jobs/{job_id}/delete", status_code=204)
async def delete_job(
    job_id: str, request: Request, user: str = Depends(get_current_user)
) -> None:
    scheduling = _scheduling(request)
    status = _status_store(request)
    job = scheduling.get_job_for_user(job_id, user)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    status.delete_for_job(job.id)
    scheduling.delete_job(job.id)


@router.post("/approvals/{denial_id}/approve", status_code=202)
async def approve_denial(
    denial_id: str, request: Request, user: str = Depends(get_current_user)
) -> ApproveResponse:
    scheduling = _scheduling(request)
    status = _status_store(request)
    denial = status.get_denial(denial_id)
    if denial is None:
        raise HTTPException(status_code=404, detail="条目不存在")
    job = scheduling.get_job_for_user(denial.job_id, user)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not denial.approvable or not denial.target:
        # 空目标在匹配语义里等于"这个工具此后一律放行"。宁可拒绝，
        # 也不给一个悄悄放宽权限的按钮。
        raise HTTPException(
            status_code=409,
            detail="这条被拒动作没有可还原的目标，无法安全地转成预授权。请改用会话里批准。",
        )

    async with _lock_for(job.id):
        # 条件更新是幂等的唯一判据：它挡得住"多跑一次"，
        # 而"预授权里是否已有这一条"只挡得住多写一行。
        if not status.resolve(denial.id, "approved"):
            return ApproveResponse(
                job_id=job.id, accepted_at=datetime.now(UTC).isoformat()
            )

        preauth = list(job.preauth)
        entry = {"tool": denial.tool, "target": denial.target}
        if entry not in preauth:
            preauth.append(entry)
            scheduling.update_job(job.id, preauth=preauth)

        still_open = status.list_unresolved(job.id)
        if still_open:
            # 还有别的待批动作：现在跑一轮只会被同样拒绝，白花成本还制造重复条目。
            return ApproveResponse(
                job_id=job.id, accepted_at=datetime.now(UTC).isoformat()
            )

        try:
            due = resume_due(job.schedule_kind, job.schedule_value, job.timezone)
        except ScheduleError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        scheduling.set_status(job.id, "active")
        scheduling.set_next_due(job.id, due)
        if due is None:
            scheduling.set_status(job.id, "done")

        refreshed = scheduling.get_job(job.id) or job
        # 名字对齐 `_start_scheduling` 里的装配（`cron_scheduler`）。
        # 拿不到就不是"跳过重跑"——那会让 202 变成一句空话，用户等一个不会来的结论。
        scheduler = getattr(request.app.state, "cron_scheduler", None)
        task_manager = getattr(request.app.state, "task_manager", None)
        if due is not None and (scheduler is None or task_manager is None):
            raise HTTPException(
                status_code=503,
                detail="批准已记录，但重跑未能触发：调度器尚未就绪。任务已恢复，会在下次到期时运行。",
            )
        if scheduler is not None and task_manager is not None and due is not None:
            try:
                task_manager.spawn(
                    f"status-approve-{job.id}",
                    scheduler.run_job_now(refreshed),
                    category="generic",
                )
            except Exception as exc:  # noqa: BLE001 - 关停期很常见，必须如实报告
                # 预授权与状态已经写好了，只是这次没跑起来。说清楚这一半，
                # 别让界面显示成"已在运行"——用户会一直等一个不会到的结论。
                raise HTTPException(
                    status_code=503,
                    detail=(
                        f"批准已记录，但重跑未能触发（{type(exc).__name__}）。"
                        "任务已恢复，会在下次到期时按调度运行。"
                    ),
                ) from exc
            scheduler.wake()

    return ApproveResponse(job_id=job.id, accepted_at=datetime.now(UTC).isoformat())


@router.post("/approvals/{denial_id}/deny")
async def deny_denial(
    denial_id: str, request: Request, user: str = Depends(get_current_user)
) -> dict[str, Any]:
    scheduling = _scheduling(request)
    status = _status_store(request)
    denial = status.get_denial(denial_id)
    if denial is None:
        raise HTTPException(status_code=404, detail="条目不存在")
    if scheduling.get_job_for_user(denial.job_id, user) is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    resolved = status.resolve(denial.id, "rejected")
    return {"denial_id": denial.id, "resolved": resolved, "status": "paused"}


@router.api_route("", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def status_root() -> None:
    """裸前缀也要回 JSON。

    `/{rest:path}` 匹配不到不带子路径的 `/api/status`，那条会落到 SPA 兜底
    拿到 200 的 `index.html`——与"整个接口面挂掉"同一种症状，只是范围小一点。
    """
    raise HTTPException(status_code=404, detail="/api/status 需要子路径")


@router.api_route("/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def status_fallback(rest: str) -> None:
    """拼错的子路径必须回 JSON。

    没有这条，请求会落到 SPA 的 `/` 挂载上拿到 200 的 `index.html`，
    前端 `res.json()` 抛一句无用的解析错误。
    只接 GET/HEAD：用错方法访问**存在**的路径时要保住 405，不能被这里改写成 404。
    """
    raise HTTPException(status_code=404, detail=f"/api/status/{rest} 不存在")
