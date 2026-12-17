"""审计落库：解析、归属、隔离与"判定优先于记录"。

这一层的失败方式决定了面板可不可信：一个默默没装上的 Handler 会让空列表看起来
像"风平浪静"。所以除了功能，还要测"采集失败时能不能被看出来"。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from opensteward.status import audit_sink
from opensteward.status.audit_sink import AUDIT_LOGGER_NAME, EVENT_NAME, ApprovalAuditHandler
from opensteward.status.store import StatusStore


@pytest.fixture()
def store(tmp_path: Path) -> StatusStore:
    from opensteward.scheduling.store import SchedulingStore

    path = tmp_path / "opensteward.db"
    SchedulingStore(path).init()
    s = StatusStore(path)
    s.init()
    audit_sink.uninstall()
    yield s
    audit_sink.uninstall()
    s.close()


def _line(**overrides: object) -> str:
    payload: dict[str, object] = {
        "event": EVENT_NAME,
        "ts": "2026-12-07T00:00:00+00:00",
        "conv_id": "web:admin:main",
        "session_id": "web:admin:main",
        "channel": "web",
        "tool_name": "write",
        "tool_call_id": "call_1",
        "tier": "approval",
        "decision": "approve",
        "decided_by": "user",
        "decided_at": "2026-12-07T00:00:00+00:00",
        "elapsed_ms": 120,
    }
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False)


def _emit(line: str) -> None:
    logging.getLogger(AUDIT_LOGGER_NAME).info(line)


class TestParsing:
    def test_valid_line_is_recorded(self, store: StatusStore) -> None:
        audit_sink.install(store)
        _emit(_line())
        rows = store.list_timeline("admin")
        assert len(rows) == 1
        assert rows[0].tool_name == "write"
        assert rows[0].decided_by == "user"
        assert rows[0].elapsed_ms == 120

    def test_non_json_line_is_ignored(self, store: StatusStore) -> None:
        audit_sink.install(store)
        _emit("启动完成")
        assert store.list_timeline("admin") == []

    def test_other_event_is_ignored(self, store: StatusStore) -> None:
        audit_sink.install(store)
        _emit(_line(event="permission_tier_changed"))
        assert store.list_timeline("admin") == []

    @pytest.mark.parametrize("missing", ["tool_name", "decision", "decided_by"])
    def test_missing_required_field_is_ignored(
        self, store: StatusStore, missing: str
    ) -> None:
        audit_sink.install(store)
        payload = json.loads(_line())
        payload.pop(missing)
        _emit(json.dumps(payload))
        assert store.list_timeline("admin") == []

    def test_feishu_line_is_dropped_and_counted(self, store: StatusStore) -> None:
        audit_sink.install(store)
        _emit(_line(session_id="feishu:ou_1", conv_id="feishu:ou_1", channel="feishu"))
        assert store.list_timeline("ou_1") == []
        assert audit_sink.collector_state(store)["dropped"] == 1

    def test_web_user_decision_without_user_id_still_attributed(
        self, store: StatusStore
    ) -> None:
        """网页点按与超时的审计行不带用户字段，归属只能靠会话键。"""
        audit_sink.install(store)
        payload = json.loads(_line(decided_by="auto:timeout"))
        payload.pop("user_id", None)
        _emit(json.dumps(payload))
        assert len(store.list_timeline("admin")) == 1


class TestResilience:
    def test_store_failure_does_not_escape(self, store: StatusStore) -> None:
        """审计写库失败绝不许冒泡回 logger/调用方。"""
        handler = ApprovalAuditHandler(store)

        def boom(**_: object) -> bool:
            raise RuntimeError("database is locked")

        handler._store = type("S", (), {"record_event": staticmethod(boom)})()  # type: ignore[assignment]
        record = logging.LogRecord(
            name=AUDIT_LOGGER_NAME, level=logging.INFO, pathname="", lineno=0,
            msg=_line(), args=(), exc_info=None,
        )
        handler.emit(record)  # 不抛
        assert handler.failures == 1

    def test_reinstall_is_idempotent(self, store: StatusStore) -> None:
        first = audit_sink.install(store)
        second = audit_sink.install(store)
        assert first is second
        _emit(_line())
        assert len(store.list_timeline("admin")) == 1

    def test_install_sets_level_so_records_actually_generate(
        self, store: StatusStore
    ) -> None:
        logger = logging.getLogger(AUDIT_LOGGER_NAME)
        original = logger.level
        logger.setLevel(logging.WARNING)
        try:
            audit_sink.install(store)
            _emit(_line())
            assert len(store.list_timeline("admin")) == 1
        finally:
            logger.setLevel(original)


class TestCollectorState:
    def test_reports_not_installed(self, store: StatusStore) -> None:
        state = audit_sink.collector_state(store)
        assert state["installed"] is False
        assert state["last_row_at"] is None

    def test_distinguishes_empty_from_not_collecting(self, store: StatusStore) -> None:
        audit_sink.install(store)
        state = audit_sink.collector_state(store)
        assert state["installed"] is True
        assert state["level_ok"] is True
        assert state["last_row_at"] is None  # 装了，但还没有行
        assert state["web_rows"] == 0

    def test_level_ok_is_computed_live_not_from_snapshot(self, store: StatusStore) -> None:
        """安装时设过 INFO；之后被调高也必须如实报告。"""
        audit_sink.install(store)
        logger = logging.getLogger(AUDIT_LOGGER_NAME)
        original = logger.level
        try:
            logger.setLevel(logging.ERROR)
            assert audit_sink.collector_state(store)["level_ok"] is False
        finally:
            logger.setLevel(original)

    def test_non_web_rows_are_reported_separately(self, store: StatusStore) -> None:
        store.record_event(
            session_id="feishu:ou_1",
            channel="feishu",
            tool_name="write",
            decision="approve",
            decided_by="user",
            elapsed_ms=0,
        )
        state = audit_sink.collector_state(store)
        assert state["web_rows"] == 0
        assert state["dropped"] == 1
