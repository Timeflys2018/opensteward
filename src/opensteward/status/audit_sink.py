"""把引擎已经发出的审批判定落库。

引擎的 `AuditLogger` 每次判定都 `info` 一行 JSON，logger 名固定
`zeyi.audit.tool_approval`，但只写到日志 sink——它自己的注释写着「持久化到 SQLite
推迟到 Sprint 1.1」。这个模块就是那一步，且**不需要改引擎**。

两条硬约束：

- **判定优先于记录**。这里任何异常都不许冒泡回原 logger：`logging` 的 Handler 异常
  会走 `handleError`，在某些配置下把调用方一起带进麻烦。审计丢了可以接受，
  审批被搞坏不行。
- **只收网页前台的判定**。后台任务的放行是预授权命中，不是"判定"，逐条记录会把
  时间线淹掉；飞书有它自己的审批卡界面。这两类在 `StatusStore` 里被丢弃并计数。
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any

from opensteward.status.store import StatusStore

AUDIT_LOGGER_NAME = "zeyi.audit.tool_approval"
EVENT_NAME = "tool_approval_decision"

#: 挂在 handler 上的标记，用来在重复安装时认出自己人。
_HANDLER_TAG = "_opensteward_status_sink"


class ApprovalAuditHandler(logging.Handler):
    """把一行审计 JSON 写进 `approval_events`。"""

    def __init__(self, store: StatusStore) -> None:
        super().__init__(level=logging.INFO)
        self._store = store
        setattr(self, _HANDLER_TAG, True)
        self.failures = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._write(record)
        except Exception:  # noqa: BLE001 - 审计绝不许影响判定
            self.failures += 1
            # 连 warning 都可能再炸（磁盘满时 logging 自己会抛），压掉它：
            # 审计丢了可以接受，把判定带崩不行。
            with contextlib.suppress(Exception):
                logging.getLogger(__name__).warning(
                    "审批判定落库失败（判定本身不受影响）", exc_info=True
                )

    def _write(self, record: logging.LogRecord) -> None:
        payload = _payload_of(record)
        if payload is None:
            return
        if payload.get("event") != EVENT_NAME:
            return
        session_id = str(payload.get("session_id") or payload.get("conv_id") or "")
        channel = str(payload.get("channel") or "")
        tool_name = str(payload.get("tool_name") or "")
        decision = str(payload.get("decision") or "")
        decided_by = str(payload.get("decided_by") or "")
        if not (tool_name and decision and decided_by):
            return
        elapsed = payload.get("elapsed_ms")
        self._store.record_event(
            session_id=session_id,
            channel=channel,
            tool_name=tool_name,
            decision=decision,
            decided_by=decided_by,
            elapsed_ms=int(elapsed) if isinstance(elapsed, (int, float)) else None,
        )


def _payload_of(record: logging.LogRecord) -> dict[str, Any] | None:
    """`AuditLogger` 用 `logger.info(json.dumps(...))` 输出，正文在 `msg`。"""
    import json

    raw = record.getMessage()
    if not raw.startswith("{"):
        return None
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def install(store: StatusStore) -> ApprovalAuditHandler | None:
    """挂上 handler；重复调用不会重复落库。

    返回挂上去的 handler（或已存在的那一个），供调用方查询失败计数。
    级别设在 **logger** 上：`record` 根本不生成时，handler 上的 level 无从生效。
    """
    logger = logging.getLogger(AUDIT_LOGGER_NAME)
    for existing in logger.handlers:
        if getattr(existing, _HANDLER_TAG, False):
            return existing if isinstance(existing, ApprovalAuditHandler) else None

    handler = ApprovalAuditHandler(store)
    logger.addHandler(handler)
    if not logger.isEnabledFor(logging.INFO):
        # 强设一个库 logger 的级别会让人没法用配置关掉它；但产品要这个面板有数据，
        # 所以设上去，并把当前级别记下来供 collector_status 如实报告。
        logger.setLevel(logging.INFO)
    return handler


def collector_state(store: StatusStore) -> dict[str, Any]:
    """面板要用它区分"没发生"与"没采到"。

    `level_ok` 每次实时判断——安装时我们自己在 logger 上设过 INFO，
    若存启动快照，它就永远是 true，恰好抓不到"后来有人调高了级别"。
    """
    logger = logging.getLogger(AUDIT_LOGGER_NAME)
    installed = any(getattr(h, _HANDLER_TAG, False) for h in logger.handlers)
    status = store.collector_status(
        installed=installed, level_ok=logger.isEnabledFor(logging.INFO)
    )
    return {
        "installed": status.installed,
        "level_ok": status.level_ok,
        "last_row_at": status.last_row_at,
        "web_rows": status.web_rows,
        "non_web_rows": status.non_web_rows,
        "dropped": status.dropped,
    }


def uninstall() -> None:
    """仅供测试清理，避免全局 logger 上堆积 handler。"""
    logger = logging.getLogger(AUDIT_LOGGER_NAME)
    for existing in list(logger.handlers):
        if getattr(existing, _HANDLER_TAG, False):
            logger.removeHandler(existing)
