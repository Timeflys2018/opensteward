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

from opensteward.search.index import SearchIndex

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncResult:
    scanned: int
    indexed: int
    error: str | None = None
    #: 库是否已全部索引过（界面据此决定"还有更多"提示）。
    done: bool = True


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
    # 空会话键必须退回 session_id：真库里 22/26 个会话的 session_key 是空串，
    # 而 web 通道的 session_id 本身就是 `web:{user}:{conv}`，归属信息在里面。
    # 不退的话 `.get(sid, sid)` 的默认值永远用不上（键存在、值是空串），
    # 归属过滤会把几乎所有内容滤掉——真机上表现为"搜什么都没结果"。
    return {str(r[0]): (str(r[1]) if str(r[1]).strip() else str(r[0])) for r in rows}


_BATCH = 500


def _pending_rows(
    sessions_db: Path, known: set[str], limit: int
) -> tuple[list[dict[str, Any]], bool]:
    """按键集翻页找出尚未索引的条目，返回 (条目, 是否已扫到头)。

    关键点：**过滤不能放在 SQL 的 LIMIT 之后**。按 `timestamp DESC LIMIT 200` 取，
    再把已索引的丢掉，窗口就永远停在最新的 200 条——索引从此不再增长，而界面上
    只表现为"老消息搜不到"。（真机复现：连跑 4 次，indexed 依次 170/0/0/0。）

    所以按 (timestamp, entry_id) 升序做键集翻页，跳过已索引的，直到凑够 limit。
    """
    out: list[dict[str, Any]] = []
    last_timestamp = ""
    last_entry = ""
    with sqlite3.connect(f"file:{sessions_db}?mode=ro", uri=True) as conn:
        while len(out) < limit:
            rows = conn.execute(
                """
                SELECT entry_id, session_id, role, timestamp, content_json
                FROM session_entries
                WHERE (timestamp, entry_id) > (?, ?)
                ORDER BY timestamp, entry_id
                LIMIT ?
                """,
                (last_timestamp, last_entry, _BATCH),
            ).fetchall()
            if not rows:
                return out, True
            for row in rows:
                entry_id = str(row[0] or "")
                last_timestamp = str(row[3] or "")
                last_entry = entry_id
                if not entry_id or entry_id in known:
                    continue
                out.append(
                    {
                        "entry_id": entry_id,
                        "session_id": str(row[1] or ""),
                        "role": str(row[2] or ""),
                        "timestamp": last_timestamp,
                        "content_json": str(row[4] or ""),
                    }
                )
                if len(out) >= limit:
                    return out, False
    return out, True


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
            rows, _done = _pending_rows(Path(sessions_db), set(), limit)
            written = index.rebuild(rows, session_key_of=key_of)
            return SyncResult(scanned=len(rows), indexed=written)
        known = index.indexed_ids()
        rows, done = _pending_rows(Path(sessions_db), known, limit)
        written = index.index_entries(rows, session_key_of=key_of)
        return SyncResult(scanned=len(rows), indexed=written, done=done)
    except sqlite3.Error as exc:
        # 上游换了表结构也只是"现在补不了"，不该让服务起不来。
        logger.warning("全文索引补齐失败：%s", exc)
        return SyncResult(scanned=0, indexed=0, error=str(exc))
