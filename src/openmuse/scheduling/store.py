"""调度存储：任务、运行历史、通知。独立库，不动引擎的会话库与记忆库。

为什么单独一个文件：会话库与记忆库是引擎所有物，上游合并会带着 schema 迁移来；
产品自己的表混进去，升级时就变成"我的 ALTER 和上游的迁移打架"。

为什么 WAL：调度循环写运行历史的同时，工具在读写任务。默认的 rollback journal
会让两边互相阻塞。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

JobStatus = Literal["active", "paused", "done", "failed"]
RunStatus = Literal["running", "ok", "failed", "needs_approval", "missed"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cron_jobs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    prompt TEXT NOT NULL,
    schedule_kind TEXT NOT NULL,
    schedule_value TEXT NOT NULL,
    timezone TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    deliver_to TEXT NOT NULL,
    preauth_json TEXT NOT NULL DEFAULT '[]',
    next_due_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cron_jobs_due ON cron_jobs(status, next_due_at);
CREATE INDEX IF NOT EXISTS idx_cron_jobs_user ON cron_jobs(user_id);

CREATE TABLE IF NOT EXISTS cron_runs (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES cron_jobs(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_cron_runs_job ON cron_runs(job_id, started_at DESC);

CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    job_id TEXT,
    conversation_id TEXT NOT NULL,
    message_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    delivered INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_notifications_pending ON notifications(delivered);

CREATE TABLE IF NOT EXISTS proactive_state (
    session_id TEXT PRIMARY KEY,
    last_entry_id TEXT NOT NULL,
    last_index INTEGER NOT NULL DEFAULT -1,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class CronJob:
    id: str
    user_id: str
    prompt: str
    schedule_kind: str
    schedule_value: str
    timezone: str
    status: str
    deliver_to: str
    preauth: list[dict[str, str]] = field(default_factory=list)
    next_due_at: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class CronRun:
    id: str
    job_id: str
    started_at: str
    finished_at: str | None
    status: str
    summary: str
    error: str | None


@dataclass
class Notification:
    id: str
    job_id: str | None
    conversation_id: str
    message: dict[str, Any]
    created_at: str


class SchedulingStore:
    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._conn: sqlite3.Connection | None = None

    @property
    def path(self) -> Path:
        return self._path

    # ---- 生命周期 -------------------------------------------------------

    def init(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._open()
        conn.executescript(_SCHEMA)
        conn.commit()

    def _open(self) -> sqlite3.Connection:
        if self._conn is None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self._path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            self._conn = conn
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ---- 任务 -----------------------------------------------------------

    def add_job(
        self,
        *,
        user_id: str,
        prompt: str,
        schedule_kind: str,
        schedule_value: str,
        timezone: str,
        deliver_to: str,
        preauth: list[dict[str, str]],
    ) -> str:
        job_id = _new_id("job")
        now = _now()
        conn = self._open()
        conn.execute(
            "INSERT INTO cron_jobs (id, user_id, prompt, schedule_kind, schedule_value, "
            "timezone, status, deliver_to, preauth_json, next_due_at, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                user_id,
                prompt,
                schedule_kind,
                schedule_value,
                timezone,
                "active",
                deliver_to,
                json.dumps(preauth, ensure_ascii=False),
                None,
                now,
                now,
            ),
        )
        conn.commit()
        return job_id

    def get_job(self, job_id: str) -> CronJob | None:
        row = self._open().execute("SELECT * FROM cron_jobs WHERE id = ?", (job_id,)).fetchone()
        return _job_of(row) if row else None

    def get_job_for_user(self, job_id: str, user_id: str) -> CronJob | None:
        job = self.get_job(job_id)
        if job is None or job.user_id != user_id:
            return None
        return job

    def list_jobs(self, user_id: str) -> list[CronJob]:
        rows = self._open().execute(
            "SELECT * FROM cron_jobs WHERE user_id = ? ORDER BY created_at", (user_id,)
        )
        return [_job_of(r) for r in rows]

    def update_job(self, job_id: str, **fields: Any) -> None:
        allowed = {
            "prompt",
            "schedule_kind",
            "schedule_value",
            "timezone",
            "deliver_to",
            "status",
            "next_due_at",
        }
        unknown = set(fields) - allowed - {"preauth"}
        if unknown:
            raise ValueError(f"不可更新的字段：{sorted(unknown)}")
        assignments: list[str] = []
        values: list[Any] = []
        for key, value in fields.items():
            if key == "preauth":
                assignments.append("preauth_json = ?")
                values.append(json.dumps(value, ensure_ascii=False))
            else:
                assignments.append(f"{key} = ?")
                values.append(value)
        assignments.append("updated_at = ?")
        values.append(_now())
        values.append(job_id)
        conn = self._open()
        conn.execute(f"UPDATE cron_jobs SET {', '.join(assignments)} WHERE id = ?", values)
        conn.commit()

    def delete_job(self, job_id: str) -> None:
        conn = self._open()
        conn.execute("DELETE FROM cron_jobs WHERE id = ?", (job_id,))
        conn.commit()

    def set_next_due(self, job_id: str, when: str | None) -> None:
        self.update_job(job_id, next_due_at=when)

    def set_status(self, job_id: str, status: str) -> None:
        self.update_job(job_id, status=status)

    def due_jobs(self, now: str) -> list[CronJob]:
        rows = self._open().execute(
            "SELECT * FROM cron_jobs WHERE status = 'active' AND next_due_at IS NOT NULL "
            "AND next_due_at <= ? ORDER BY next_due_at",
            (now,),
        )
        return [_job_of(r) for r in rows]

    def next_due_at(self) -> str | None:
        row = self._open().execute(
            "SELECT MIN(next_due_at) AS due FROM cron_jobs "
            "WHERE status = 'active' AND next_due_at IS NOT NULL"
        ).fetchone()
        return row["due"] if row and row["due"] else None

    # ---- 运行历史 -------------------------------------------------------

    def start_run(self, job_id: str) -> str:
        run_id = _new_id("run")
        conn = self._open()
        conn.execute(
            "INSERT INTO cron_runs (id, job_id, started_at, finished_at, status, summary, error) "
            "VALUES (?,?,?,?,?,?,?)",
            (run_id, job_id, _now(), None, "running", "", None),
        )
        conn.commit()
        return run_id

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        summary: str = "",
        error: str | None = None,
    ) -> None:
        conn = self._open()
        conn.execute(
            "UPDATE cron_runs SET finished_at = ?, status = ?, summary = ?, error = ? WHERE id = ?",
            (_now(), status, summary, error, run_id),
        )
        conn.commit()

    def list_runs(self, job_id: str, limit: int = 20) -> list[CronRun]:
        rows = self._open().execute(
            "SELECT * FROM cron_runs WHERE job_id = ? ORDER BY started_at DESC LIMIT ?",
            (job_id, limit),
        )
        return [_run_of(r) for r in rows]

    def get_run(self, run_id: str) -> CronRun | None:
        row = self._open().execute("SELECT * FROM cron_runs WHERE id = ?", (run_id,)).fetchone()
        return _run_of(row) if row else None

    def list_recent_runs_for_user(self, user_id: str, limit: int = 50) -> list[CronRun]:
        """跨任务取最近运行，按任务归属过滤。

        `cron_runs` 没有 `user_id`，也不该为这件事加列（没有迁移框架），
        所以只能 JOIN 回去取归属。
        """
        rows = self._open().execute(
            "SELECT r.* FROM cron_runs r JOIN cron_jobs j ON r.job_id = j.id "
            "WHERE j.user_id = ? ORDER BY r.started_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [_run_of(r) for r in rows]

    # ---- 主动记忆水位 ---------------------------------------------------

    def proactive_watermark(self, session_id: str) -> str | None:
        row = self._open().execute(
            "SELECT last_entry_id FROM proactive_state WHERE session_id = ?", (session_id,)
        ).fetchone()
        return str(row["last_entry_id"]) if row else None

    def set_proactive_watermark(
        self, session_id: str, entry_id: str, *, index: int | None = None
    ) -> None:
        """水位只前进不后退——倒退会让同一段对话被反复抽取。"""
        conn = self._open()
        row = conn.execute(
            "SELECT last_index FROM proactive_state WHERE session_id = ?", (session_id,)
        ).fetchone()
        stored = int(row["last_index"]) if row else -1
        resolved = index if index is not None else _ordinal_of(entry_id, fallback=stored + 1)
        if resolved < stored:
            return
        conn.execute(
            "INSERT INTO proactive_state (session_id, last_entry_id, last_index, updated_at) "
            "VALUES (?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET "
            "last_entry_id=excluded.last_entry_id, last_index=excluded.last_index, "
            "updated_at=excluded.updated_at",
            (session_id, entry_id, resolved, _now()),
        )
        conn.commit()

    # ---- 通知 -----------------------------------------------------------

    def record_notification(
        self,
        *,
        job_id: str | None,
        conversation_id: str,
        message: dict[str, Any],
    ) -> str:
        notification_id = _new_id("ntf")
        conn = self._open()
        conn.execute(
            "INSERT INTO notifications (id, job_id, conversation_id, message_json, created_at, "
            "delivered) VALUES (?,?,?,?,?,0)",
            (
                notification_id,
                job_id,
                conversation_id,
                json.dumps(message, ensure_ascii=False),
                _now(),
            ),
        )
        conn.commit()
        return notification_id

    def list_recent_notifications(self, user_id: str, limit: int = 50) -> list[Notification]:
        """经所属任务取归属；**没有归属任务的通知一律不返回**。

        `notifications` 既没有 `user_id` 也没有外键，删任务后留下的孤儿行
        若被 JOIN 出来就是"某个陌生人看不到了、但别人能看到"的泄露。
        """
        rows = self._open().execute(
            "SELECT n.* FROM notifications n JOIN cron_jobs j ON n.job_id = j.id "
            "WHERE j.user_id = ? ORDER BY n.created_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        out: list[Notification] = []
        for row in rows:
            try:
                message = json.loads(row["message_json"])
            except (json.JSONDecodeError, TypeError):
                message = {}
            out.append(
                Notification(
                    id=row["id"],
                    job_id=row["job_id"],
                    conversation_id=row["conversation_id"],
                    message=message if isinstance(message, dict) else {},
                    created_at=row["created_at"],
                )
            )
        return out

    def mark_delivered(self, notification_id: str) -> None:
        conn = self._open()
        conn.execute("UPDATE notifications SET delivered = 1 WHERE id = ?", (notification_id,))
        conn.commit()

    def pending_notifications(self) -> list[Notification]:
        rows = self._open().execute(
            "SELECT * FROM notifications WHERE delivered = 0 ORDER BY created_at"
        )
        return [
            Notification(
                id=r["id"],
                job_id=r["job_id"],
                conversation_id=r["conversation_id"],
                message=json.loads(r["message_json"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]


def _ordinal_of(entry_id: str, *, fallback: int) -> int:
    """从 `e12` 这类 id 取出序数；取不到就用 fallback（保证仍然前进）。"""
    digits = ""
    for char in reversed(entry_id):
        if not char.isdigit():
            break
        digits = char + digits
    return int(digits) if digits else fallback


def _job_of(row: sqlite3.Row) -> CronJob:
    return CronJob(
        id=row["id"],
        user_id=row["user_id"],
        prompt=row["prompt"],
        schedule_kind=row["schedule_kind"],
        schedule_value=row["schedule_value"],
        timezone=row["timezone"],
        status=row["status"],
        deliver_to=row["deliver_to"],
        preauth=json.loads(row["preauth_json"]),
        next_due_at=row["next_due_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _run_of(row: sqlite3.Row) -> CronRun:
    return CronRun(
        id=row["id"],
        job_id=row["job_id"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        status=row["status"],
        summary=row["summary"],
        error=row["error"],
    )
