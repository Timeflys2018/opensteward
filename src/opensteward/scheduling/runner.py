"""任务执行器：在自己的会话里跑一次、写运行历史、只交出结论。

三个细节都是踩过或算过的：

- 会话键 `web:{owner}:cron:{job}`：裸 `cron:` 前缀在 `memory_scope_of` 里落进 `legacy`，
  任务读不到用户记忆。这个前缀保证它解析成 `personal`，与网页上的记忆是同一份。
- 只返回 `Done.final_message`：过程留在任务自己的会话里，往用户主会话灌过程等于制造噪音。
- 审批拒绝归为 `needs_approval` 而不是 `failed`：它需要用户点一下，不是需要修 bug。
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opensteward.scheduling.approval import JobApprovalHook
from opensteward.scheduling.store import CronJob, SchedulingStore
from zeyi.core.agent.runner import RunRequest, RunResult

logger = logging.getLogger(__name__)

_PERSONAL_PREFIX = "web:"


def cron_session_id(user_id: str, job_id: str) -> str:
    """任务会话键。`web:` 前缀是为了让记忆解析成 personal（见模块文档）。"""
    return f"{_PERSONAL_PREFIX}{user_id}:cron:{job_id}"


@dataclass
class RunOutcome:
    status: str
    conclusion: str
    run_id: str
    approval_needed: list[str]


class JobRunner:
    def __init__(
        self,
        *,
        store: SchedulingStore,
        engine: Any,
        deps: Any,
        workspace_root: Path | str,
        gated_tools: list[str],
        agent_id: str = "default",
        workspace_id: str = "default",
        denials: Any = None,
    ) -> None:
        self._store = store
        self._engine = engine
        self._deps = deps
        self._workspace_root = Path(workspace_root)
        self._gated = list(gated_tools)
        self._agent_id = agent_id
        self._workspace_id = workspace_id
        #: 结构化拒绝的落点（`StatusStore`）。为 None 时只留字符串，
        #: 保持 P2 的行为与断言不变。
        self._denials = denials
        self.last_preauth: list[dict[str, str]] = []

    def run_sync(self, job: CronJob) -> RunOutcome:
        return asyncio.run(self.run(job))

    async def run(self, job: CronJob) -> RunOutcome:
        run_id = self._store.start_run(job.id)
        self.last_preauth = list(job.preauth)
        hook = JobApprovalHook(preauth=job.preauth, gated_tools=self._gated)
        deps = self._with_hook(hook)

        workspace = self._workspace_for(job.user_id)
        request = RunRequest(
            session_id=cron_session_id(job.user_id, job.id),
            workspace_id=self._workspace_id,
            agent_id=self._agent_id,
            user_message=job.prompt,
        )

        try:
            result: RunResult = await self._engine.run(
                request, deps, tool_workspace_path=workspace
            )
        except asyncio.CancelledError:
            self._store.finish_run(run_id, status="failed", error="cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - 任何失败都要落到运行历史里
            logger.warning("任务 %s 运行失败", job.id, exc_info=True)
            self._store.finish_run(run_id, status="failed", error=f"{type(exc).__name__}: {exc}")
            return RunOutcome(
                status="failed", conclusion="", run_id=run_id, approval_needed=[]
            )

        conclusion = (result.final_text or "").strip()
        if hook.denied or "approval" in (result.terminated_by or ""):
            reason = "；".join(hook.denied) or result.terminated_by
            self._store.finish_run(
                run_id, status="needs_approval", summary=conclusion, error=reason
            )
            self._record_denials(run_id, job, hook)
            return RunOutcome(
                status="needs_approval",
                conclusion=conclusion,
                run_id=run_id,
                approval_needed=list(hook.denied),
            )

        self._store.finish_run(run_id, status="ok", summary=conclusion)
        return RunOutcome(
            status="ok", conclusion=conclusion, run_id=run_id, approval_needed=[]
        )

    def _record_denials(self, run_id: str, job: CronJob, hook: JobApprovalHook) -> None:
        """面板要能逐条批准，就需要结构化的 `{tool, target}`。

        落库失败不影响本次运行的结论——运行历史已经写完了，
        为了一条展示用的记录把结果改成失败是本末倒置。
        """
        if self._denials is None or not hook.denials:
            return
        try:
            self._denials.record_denials(
                run_id=run_id, job_id=job.id, entries=list(hook.denials)
            )
        except Exception:  # noqa: BLE001 - 展示层的失败不许翻转运行结论
            logger.warning("被拒条目落库失败：job=%s run=%s", job.id, run_id, exc_info=True)

    def _with_hook(self, hook: JobApprovalHook) -> Any:
        # 引擎的 deps 是 dataclass；测试替身可能不是，那就原样透传。
        if dataclasses.is_dataclass(self._deps) and not isinstance(self._deps, type):
            return dataclasses.replace(self._deps, tool_approval_hook=hook, channel="cron")
        return self._deps

    def _workspace_for(self, user_id: str) -> Path:
        path = self._workspace_root / f"cron_{user_id}"
        path.mkdir(parents=True, exist_ok=True)
        return path
