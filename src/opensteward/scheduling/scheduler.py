"""调度循环：睡到最近一次到期，可被新任务唤醒，多 worker 时单飞。

三个设计点：

- **睡到点，不空转**：`next_due_at` 是索引查询，睡到那一刻比每 30 秒醒一次省得多。
- **可唤醒**：新建一个"1 分钟后"的任务不该等到下一轮扫描。`cron_add` 之后 `wake()` 一下。
- **单飞**：拿不到锁就跳过本轮。两个 worker 同时跑同一个任务会重复投递通知。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from opensteward.scheduling.notify import NotificationService
from opensteward.scheduling.runner import JobRunner
from opensteward.scheduling.schedule import next_due, parse_schedule, runs_to_backfill
from opensteward.scheduling.store import CronJob, SchedulingStore

logger = logging.getLogger(__name__)

#: 没有任何任务时的默认睡眠上限：让"外部写入的任务"最迟这么久被发现。
IDLE_SLEEP_SECONDS = 60.0
#: 单个任务两次检查之间最多提前多久醒（防止时钟漂移导致错过）。
_EARLY_WAKE = timedelta(seconds=1)


class Scheduler:
    def __init__(
        self,
        *,
        store: SchedulingStore,
        runner: JobRunner,
        notifications: NotificationService,
        lock_manager: Any = None,
        now: Any = None,
    ) -> None:
        self._store = store
        self._runner = runner
        self._notifications = notifications
        self._lock_manager = lock_manager
        self._now = now or (lambda: datetime.now(UTC))
        self._wake = asyncio.Event()
        self._ticking = asyncio.Lock()

    def wake(self) -> None:
        """有新任务/改动时叫醒循环。"""
        self._wake.set()

    async def run_forever(self) -> None:
        logger.info("定时任务调度循环已启动")
        try:
            while True:
                await self._sleep_until_next_due()
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001 - 一轮失败不能让循环退出
                    logger.warning("调度轮次失败，等下一轮", exc_info=True)
        except asyncio.CancelledError:
            logger.info("定时任务调度循环已停止")
            raise

    async def _sleep_until_next_due(self) -> None:
        due = self._store.next_due_at()
        timeout = IDLE_SLEEP_SECONDS
        if due:
            wait = (_parse(due) - self._now()).total_seconds()
            timeout = max(0.0, min(IDLE_SLEEP_SECONDS, wait))

        self._wake.clear()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._wake.wait(), timeout=timeout)

    async def tick(self) -> list[str]:
        """跑一轮到期任务，返回被执行的任务 ID。测试直接调它，不必等真实时间。"""
        async with self._ticking:
            if not await self._acquire():
                logger.debug("另一个 worker 正在调度，跳过本轮")
                return []
            try:
                now = self._now()
                due = self._store.due_jobs(now.isoformat())
                executed: list[str] = []
                for job in due:
                    await self._run_job(job, now)
                    executed.append(job.id)
                return executed
            finally:
                await self._release()

    async def _acquire(self) -> bool:
        if self._lock_manager is None:
            return True
        try:
            self._lock_token = await self._lock_manager.acquire(
                "opensteward:cron:tick", ttl_ms=60_000
            )
            return True
        except Exception:  # noqa: BLE001 - 抢不到就跳过，这正是单飞的语义
            return False

    async def _release(self) -> None:
        if self._lock_manager is None:
            return
        token = getattr(self, "_lock_token", None)
        if token:
            try:
                await self._lock_manager.release("opensteward:cron:tick", token)
            except Exception:  # noqa: BLE001
                logger.debug("释放调度锁失败", exc_info=True)

    async def _run_job(self, job: CronJob, now: datetime) -> None:
        spec = parse_schedule(job.schedule_kind, job.schedule_value, timezone_name=job.timezone)
        last_due = _parse(job.next_due_at) if job.next_due_at else now
        backfill = runs_to_backfill(spec, last_due=last_due, now=now)

        self._store.set_next_due(job.id, _after(spec, now, job.timezone))
        if spec.kind == "once":
            self._store.set_status(job.id, "done")

        if backfill.missed:
            run_id = self._store.start_run(job.id)
            self._store.finish_run(
                run_id,
                status="missed",
                summary=f"停机期间错过 {backfill.missed} 次，只补跑一次",
            )

        if not backfill.run_now:
            return

        await self.run_job_now(job)

    async def run_job_now(self, job: CronJob, *, deliver: bool = True) -> Any:
        """跑一次并处理结果：需要审批就暂停+请求，成功就投递结论。

        三处共用：调度器到期运行、状态面板的批准重跑、工具的 `cron_run`。
        各写一份的后果已经出现过——工具那条路径不会暂停任务，
        于是被拒动作写进去了、待批列表却看不到它，任务再也回不到活动。

        `deliver=False` 只给用户当场发起的那次（`cron_run`）：结论作为工具结果回到
        当前对话，再往投递目标发一遍就是同一条消息看两次。
        审批请求不受这个开关影响——它必须到达用户，否则任务停在那里没人知道。
        """
        outcome = await self._runner.run(job)

        if outcome.status == "needs_approval":
            self._store.set_status(job.id, "paused")
            await self._notifications.deliver(
                job_id=job.id,
                conversation_id=job.deliver_to,
                text=_approval_ask(job, outcome.approval_needed),
                job_title=job.prompt[:40],
            )
            return outcome

        if outcome.status != "ok":
            return outcome

        if deliver and outcome.conclusion:
            await self._notifications.deliver(
                job_id=job.id,
                conversation_id=job.deliver_to,
                text=outcome.conclusion,
                job_title=job.prompt[:40],
            )
        return outcome


def _after(spec: Any, now: datetime, tz_name: str) -> str:
    when = next_due(spec, now=now, tz=ZoneInfo(tz_name))
    if when <= now and spec.kind != "once":
        when = now + (spec.timedelta or timedelta(minutes=1))
    return when.isoformat()


def _parse(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _approval_ask(job: CronJob, denied: list[str]) -> str:
    asked = "\n".join(f"- {d}" for d in denied) or "- （未记录到具体动作）"
    return (
        f"任务「{job.prompt[:40]}」需要你确认才能继续，已暂停。\n"
        f"它想执行：\n{asked}\n"
        "批准后我会把该动作加入这个任务的预授权；如果没有其它待批动作，任务会恢复并立即补跑一次。"
    )
