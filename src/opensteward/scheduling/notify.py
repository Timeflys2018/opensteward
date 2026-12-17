"""把后台结论送到用户面前。

顺序是这个模块存在的全部理由：**先写入会话存储，再推送**。反过来（先推送后落库）意味着
页面关着时结论就没了——而"关掉页面、回来还有"正是这个产品的承诺。

推送只是让"正开着页面的人"立刻看到；没人在线不算失败。
Web 端的范围到此为止：真正的离线提醒由飞书承担，这里不冒充浏览器推送。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Protocol

from opensteward.scheduling.store import SchedulingStore
from zeyi.models import now_iso
from zeyi.models.session import MessageEntry, SessionTree
from zeyi.storage.session.base import SessionStore

logger = logging.getLogger(__name__)


class Notifier(Protocol):
    async def push(self, conversation_id: str, payload: dict[str, Any]) -> int:
        """返回实际推送到的连接数；0 表示没人在线（不是错误）。"""


@dataclass
class DeliveryResult:
    notification_id: str
    persisted: bool
    pushed_to: int
    error: str | None = None


class NotificationService:
    def __init__(
        self,
        *,
        store: SchedulingStore,
        session_store: SessionStore,
        notifier: Notifier | None = None,
    ) -> None:
        self._store = store
        self._sessions = session_store
        self._notifier = notifier

    async def deliver(
        self,
        *,
        job_id: str | None,
        conversation_id: str,
        text: str,
        job_title: str = "",
    ) -> DeliveryResult:
        message = {
            "role": "assistant",
            "text": text,
            "source": "cron",
            "job_id": job_id,
            "job_title": job_title,
            "created_at": now_iso(),
        }

        try:
            await self._persist(conversation_id, text, job_id)
        except Exception as exc:  # noqa: BLE001 - 写入失败必须如实上报，不能假装送达
            logger.warning("后台结论写入会话失败 conversation=%s", conversation_id, exc_info=True)
            return DeliveryResult(
                notification_id="",
                persisted=False,
                pushed_to=0,
                error=f"{type(exc).__name__}: {exc}",
            )

        notification_id = self._store.record_notification(
            job_id=job_id, conversation_id=conversation_id, message=message
        )

        pushed = 0
        if self._notifier is not None:
            try:
                pushed = await self._notifier.push(conversation_id, message)
            except Exception:  # noqa: BLE001 - 推送失败不影响"已落库"这个事实
                logger.warning("后台通知推送失败 conversation=%s", conversation_id, exc_info=True)
                return DeliveryResult(
                    notification_id=notification_id,
                    persisted=True,
                    pushed_to=0,
                    error="push-failed",
                )

        self._store.mark_delivered(notification_id)
        return DeliveryResult(notification_id=notification_id, persisted=True, pushed_to=pushed)

    async def _persist(self, conversation_id: str, text: str, job_id: str | None) -> None:
        tree = await self._sessions.load(conversation_id)
        if tree is None:
            tree = SessionTree.model_validate(
                {
                    "header": {
                        "id": conversation_id,
                        "workspace_id": "default",
                        "agent_id": "default",
                    }
                }
            )
            await self._sessions.save_header(tree)

        entry = MessageEntry(
            id=f"cron_{job_id or 'x'}_{len(tree.entries)}",
            parent_id=tree.leaf_id,
            timestamp=now_iso(),
            role="assistant",
            content=text,
            # 来源写进 metadata：前端据此渲染"来自后台任务"，而不是普通对话回复。
            metadata={"source": "cron", "job_id": job_id} if job_id else {"source": "cron"},
        )
        tree.entries[entry.id] = entry
        tree.order.append(entry.id)
        tree.leaf_id = entry.id
        await self._sessions.append_entry(conversation_id, entry, leaf_id=entry.id)


class WebNotifier:
    """把通知推给该会话已连接的客户端。

    引擎的 `ConnectionRegistry` 按 **user_id** 索引连接，所以这里先从会话键
    `web:{user}:…` 取回 user，再逐个连接发 `chat.notify`。
    """

    def __init__(self, registry: Any) -> None:
        self._registry = registry

    async def push(self, conversation_id: str, payload: dict[str, Any]) -> int:
        user_id = _user_of(conversation_id)
        if not user_id:
            return 0
        sent = 0
        for ws in self._registry.get_connections(user_id):
            envelope = json.dumps(
                {
                    "type": "chat.notify",
                    "conversation_id": conversation_id,
                    "data": payload,
                },
                ensure_ascii=False,
            )
            try:
                await ws.send_text(envelope)
                sent += 1
            except Exception:  # noqa: BLE001 - 断开的连接不该让整次投递失败
                logger.debug("通知推送时连接已断开", exc_info=True)
        return sent


def _user_of(conversation_id: str) -> str:
    if not conversation_id.startswith("web:"):
        return ""
    head, _, _rest = conversation_id[len("web:") :].partition(":")
    return head
