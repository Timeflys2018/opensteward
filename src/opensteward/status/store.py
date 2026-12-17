"""状态面板的存储层：审批判定流水与被拒条目。

与 P2 的三张表同库（`~/.opensteward/opensteward.db`），但**只新增两张表**，不动已有表——
`SchedulingStore.init()` 只跑 `CREATE TABLE IF NOT EXISTS`，没有迁移框架，
给 P2 的表加列等于自建一套迁移，成本远高于收益。

两条归属规则在这里落地，因为它们是「谁能看到这一行」的唯一判据：

- **审批判定**的归属只能从会话键解析。引擎的网页审批行不带 `user_id`（点按与超时两条
  路径都只传 `conv_id`），而 `conv_id` 就是 `web:<owner>:<conv>`。解析不出就丢弃，
  不给任何用户看。
- **被拒条目**的归属经 `job_id` 反查任务，与任务本身的归属保持一致。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

#: 会话键里取归属的前缀。与 `zeyi.channels.web.chat.web_session_id` 的产出形状绑定。
_WEB_PREFIX = "web:"

#: 进时间线的判定来源。白名单而不是黑名单：新增的自动来源默认不进，
#: 否则每加一种自动放行都要回来改一次降噪规则。
TIMELINE_DECIDED_BY = ("user", "auto:timeout", "auto:no-hook")

Resolution = Literal["approved", "rejected"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS approval_events (
    id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL,
    conv_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    decision TEXT NOT NULL,
    decided_by TEXT NOT NULL,
    elapsed_ms INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_approval_events_owner
    ON approval_events(owner_key, created_at);

CREATE TABLE IF NOT EXISTS job_denials (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    job_id TEXT NOT NULL REFERENCES cron_jobs(id) ON DELETE CASCADE,
    tool TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL,
    approvable INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    resolution TEXT,
    -- 「可批准」与「有明确目标」必须同时成立：空目标在匹配语义里等于
    -- 「这个工具此后一律放行」，库层就不许这种组合存在。
    CHECK (approvable = 0 OR (target IS NOT NULL AND target <> ''))
);
CREATE INDEX IF NOT EXISTS idx_job_denials_job
    ON job_denials(job_id, resolved_at);
-- 去重下沉到库层：应用层「先查后插」在并发下会漏，
-- 而「同一运行里同一动作被拒两次」是模型重试的常规产物。
CREATE UNIQUE INDEX IF NOT EXISTS idx_job_denials_unique
    ON job_denials(run_id, tool, target);
"""


def owner_of_session(session_id: str) -> str | None:
    """`web:<owner>:<rest>` → `<owner>`；不是这个形状就返回 None。

    账号 id 在启动时就被 `memory_scope` 拒绝含冒号，所以这里按第一个 `:` 切开不会串号。
    """
    if not isinstance(session_id, str) or not session_id.startswith(_WEB_PREFIX):
        return None
    rest = session_id[len(_WEB_PREFIX) :]
    owner, sep, _tail = rest.partition(":")
    if not sep or not owner:
        return None
    return owner


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True)
class ApprovalEvent:
    id: str
    owner_key: str
    conv_id: str
    channel: str
    tool_name: str
    decision: str
    decided_by: str
    elapsed_ms: int | None
    created_at: str


@dataclass(frozen=True)
class Denial:
    id: str
    run_id: str
    job_id: str
    tool: str
    target: str
    description: str
    approvable: bool
    created_at: str
    resolved_at: str | None
    resolution: str | None


@dataclass(frozen=True)
class CollectorStatus:
    installed: bool
    level_ok: bool
    last_row_at: str | None
    web_rows: int
    non_web_rows: int
    dropped: int


class StatusStore:
    """两张新表的读写。连接独立于 `SchedulingStore`，但同一个库文件。"""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._conn: sqlite3.Connection | None = None
        self.dropped = 0

    @property
    def path(self) -> Path:
        return self._path

    def init(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._open()
        conn.executescript(_SCHEMA)
        conn.commit()

    def _open(self) -> sqlite3.Connection:
        if self._conn is None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self._path, check_same_thread=False, timeout=2.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            # 级联删除与 CHECK 都依赖这一句；独立连接必须自己再设一次。
            conn.execute("PRAGMA foreign_keys=ON")
            self._conn = conn
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ---- 审批判定 -------------------------------------------------------

    def record_event(
        self,
        *,
        session_id: str,
        channel: str,
        tool_name: str,
        decision: str,
        decided_by: str,
        elapsed_ms: int | None,
    ) -> bool:
        """落一行判定；归属解析不出就丢弃并返回 False。

        `channel` 只接受 `web`：飞书的判定行有它自己的界面（审批卡），
        混进这个面板只会带来"无法归属"的行。
        """
        if channel != "web":
            self.dropped += 1
            return False
        owner = owner_of_session(session_id)
        if owner is None:
            self.dropped += 1
            return False
        self._open().execute(
            "INSERT INTO approval_events (id, owner_key, conv_id, channel, tool_name, "
            "decision, decided_by, elapsed_ms, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                _new_id("ev"),
                owner,
                session_id,
                channel,
                tool_name,
                decision,
                decided_by,
                elapsed_ms,
                _now(),
            ),
        )
        self._open().commit()
        return True

    def list_timeline(self, owner_key: str, limit: int = 50) -> list[ApprovalEvent]:
        """只返回进了白名单的判定——自动放行不是"用户做的决定"。"""
        marks = ",".join("?" for _ in TIMELINE_DECIDED_BY)
        rows = self._open().execute(
            "SELECT * FROM approval_events WHERE owner_key = ? AND decided_by IN ("
            + marks
            + ") ORDER BY created_at DESC LIMIT ?",
            (owner_key, *TIMELINE_DECIDED_BY, limit),
        ).fetchall()
        return [_event_of(r) for r in rows]

    def collector_status(self, *, installed: bool, level_ok: bool) -> CollectorStatus:
        """三分态的依据：装了没、级别够不够、有没有行、行来自哪个渠道。"""
        conn = self._open()
        row = conn.execute(
            "SELECT MAX(created_at) AS last, "
            "SUM(CASE WHEN channel = 'web' THEN 1 ELSE 0 END) AS web_rows, "
            "SUM(CASE WHEN channel <> 'web' THEN 1 ELSE 0 END) AS other_rows "
            "FROM approval_events"
        ).fetchone()
        return CollectorStatus(
            installed=installed,
            level_ok=level_ok,
            last_row_at=row["last"] if row else None,
            web_rows=int(row["web_rows"] or 0) if row else 0,
            non_web_rows=int(row["other_rows"] or 0) if row else 0,
            dropped=self.dropped,
        )

    # ---- 被拒条目 -------------------------------------------------------

    def record_denials(
        self, *, run_id: str, job_id: str, entries: list[dict[str, Any]]
    ) -> int:
        """写入被拒条目，按 `(run_id, tool, target)` 去重。

        同一次运行里同一个动作可能被拒两次（模型重试），重复卡片只会让用户多删一遍。
        """
        conn = self._open()
        inserted = 0
        for entry in entries:
            tool = str(entry.get("tool") or "").strip()
            target = str(entry.get("target") or "").strip()
            if not tool:
                continue
            row = conn.execute(
                "SELECT 1 FROM job_denials WHERE run_id = ? AND tool = ? AND target = ?",
                (run_id, tool, target),
            ).fetchone()
            if row is not None:
                continue
            conn.execute(
                "INSERT INTO job_denials (id, run_id, job_id, tool, target, description, "
                "approvable, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    _new_id("dn"),
                    run_id,
                    job_id,
                    tool,
                    target,
                    str(entry.get("description") or ""),
                    1 if target else 0,
                    _now(),
                ),
            )
            inserted += 1
        conn.commit()
        return inserted

    def list_unresolved(self, job_id: str) -> list[Denial]:
        """**任务维度**的全部未解决条目，不是某一次运行的。

        只列最新一次运行的条目，会让更早的条目既看不见又清不掉，任务永远回不到 active。
        """
        rows = self._open().execute(
            "SELECT * FROM job_denials WHERE job_id = ? AND resolved_at IS NULL "
            "ORDER BY created_at ASC",
            (job_id,),
        ).fetchall()
        return [_denial_of(r) for r in rows]

    def get_denial(self, denial_id: str) -> Denial | None:
        row = self._open().execute(
            "SELECT * FROM job_denials WHERE id = ?", (denial_id,)
        ).fetchone()
        return _denial_of(row) if row else None

    def resolve(self, denial_id: str, resolution: Resolution) -> bool:
        """条件更新，是幂等的唯一判据。

        返回 False 表示这一条已经被处理过。用"预授权里是否已有"判断重复是不行的：
        那只挡得住多写一行，挡不住多跑一次。
        """
        conn = self._open()
        cur = conn.execute(
            "UPDATE job_denials SET resolved_at = ?, resolution = ? "
            "WHERE id = ? AND resolved_at IS NULL",
            (_now(), resolution, denial_id),
        )
        conn.commit()
        return cur.rowcount > 0

    def delete_for_job(self, job_id: str) -> None:
        """显式清理。级联也会做，但只在两条连接都开了 foreign_keys 时才生效。"""
        conn = self._open()
        conn.execute("DELETE FROM job_denials WHERE job_id = ?", (job_id,))
        conn.commit()


def _event_of(row: sqlite3.Row) -> ApprovalEvent:
    return ApprovalEvent(
        id=row["id"],
        owner_key=row["owner_key"],
        conv_id=row["conv_id"],
        channel=row["channel"],
        tool_name=row["tool_name"],
        decision=row["decision"],
        decided_by=row["decided_by"],
        elapsed_ms=row["elapsed_ms"],
        created_at=row["created_at"],
    )


def _denial_of(row: sqlite3.Row) -> Denial:
    return Denial(
        id=row["id"],
        run_id=row["run_id"],
        job_id=row["job_id"],
        tool=row["tool"],
        target=row["target"],
        description=row["description"],
        approvable=bool(row["approvable"]),
        created_at=row["created_at"],
        resolved_at=row["resolved_at"],
        resolution=row["resolution"],
    )


def dumps(entries: list[dict[str, str]]) -> str:
    return json.dumps(entries, ensure_ascii=False)
