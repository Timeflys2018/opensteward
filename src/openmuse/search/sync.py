"""把引擎会话库里的消息补给全文索引。

只读引擎的库，写入产品自己的索引——这是 AGENTS.md 定过的规矩（混进去等于让自己
的 ALTER 和上游迁移打架）。所以这里每一条都按"外部数据源"处理：列名对不上就不补，
而不是崩。
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openmuse.search.index import SearchIndex

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncResult:
    scanned: int
    indexed: int
    error: str | None = None


def session_key_owners(sessions_db: Path) -> dict[str, str]:
    """session_id → session_key。

    用 `sessions.session_key`，不是 `workspace_id`：后者的值形如 `admin`，
    拿它当会话键会让归属判定（`web:{owner}:` 前缀）永远匹配不上，于是搜索
    什么都搜不到。这是真机踩到的——引擎确实建了 `session_key` 列。
    """
    if not sessions_db.is_file():
        return {}
    try:
        with sqlite3.connect(f"file:{sessions_db}?mode=ro", uri=True) as conn:
            rows = conn.execute("SELECT id, session_key FROM sessions").fetchall()
    except sqlite3.Error:
        # 老版本没有这一列时退回 workspace_id，至少不会让补齐彻底停掉。
        try:
            with sqlite3.connect(f"file:{sessions_db}?mode=ro", uri=True) as conn:
                rows = conn.execute("SELECT id, workspace_id FROM sessions").fetchall()
        except sqlite3.Error:
            return {}
    return {str(r[0]): str(r[1]) for r in rows}


def _pending_rows(sessions_db: Path, known: set[str], limit: int) -> list[dict[str, Any]]:
    with sqlite3.connect(f"file:{sessions_db}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            """
            SELECT entry_id, session_id, role, timestamp, content_json
            FROM session_entries
            ORDER BY timestamp DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        entry_id = str(row[0] or "")
        if not entry_id or entry_id in known:
            continue
        out.append(
            {
                "entry_id": entry_id,
                "session_id": str(row[1] or ""),
                "role": str(row[2] or ""),
                "timestamp": str(row[3] or ""),
                "content_json": str(row[4] or ""),
            }
        )
    return out


def sync(
    index: SearchIndex,
    sessions_db: Path,
    *,
    limit: int = 5000,
    rebuild: bool = False,
) -> SyncResult:
    """补齐尚未索引的消息；`rebuild` 时先清空。

    增量而不是每次全量：库里 2000+ 条时全量重建会让"刚攒下的对话"每次都重算一遍。
    """
    if not Path(sessions_db).is_file():
        return SyncResult(scanned=0, indexed=0, error="会话库不存在")

    key_of = session_key_owners(Path(sessions_db))
    try:
        if rebuild:
            rows = _pending_rows(Path(sessions_db), set(), limit)
            written = index.rebuild(rows, session_key_of=key_of)
            return SyncResult(scanned=len(rows), indexed=written)
        known = index.indexed_ids()
        rows = _pending_rows(Path(sessions_db), known, limit)
        written = index.index_entries(rows, session_key_of=key_of)
        return SyncResult(scanned=len(rows), indexed=written)
    except sqlite3.Error as exc:
        # 上游换了表结构也只是"现在补不了"，不该让服务起不来。
        logger.warning("全文索引补齐失败：%s", exc)
        return SyncResult(scanned=0, indexed=0, error=str(exc))
