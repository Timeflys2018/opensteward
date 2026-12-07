"""全文索引：中文双字词必须能搜到。

这一条的由来是一个实测结论：SQLite 自带的两个分词器都不适合中文——

- `unicode61` 把整段连续中文当成**一个词**，"我喜欢喝手冲咖啡" 里搜 "咖啡" 命中 0；
- `trigram` 要求至少 3 个字符，"咖啡" 命中 0，"咖啡因" 才命中。

而中文搜索最常用的单位正是双字词。所以在索引侧做二分法：中文按相邻两字切 token，
查询也按同样规则切，多 token 用 AND 连接。
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
_WORD = re.compile(r"[0-9A-Za-z_]+")

RESULT_LIMIT = 50
SNIPPET_CHARS = 160
SNIPPET_LEAD = 24
MAX_QUERY_TOKENS = 32


def snippet_around(body: str, query: str) -> str:
    """截一段**包含命中词**的摘要。

    直接取前 N 字是错的：FTS 匹配整条正文，命中词可能在 200 字之后，
    于是用户看到一条结果却看不出匹配在哪里。找不到命中词时退回开头。
    """
    needle = (query or "").strip()
    if not needle:
        return body[:SNIPPET_CHARS]
    at = body.lower().find(needle.lower())
    if at < 0:
        return body[:SNIPPET_CHARS]
    start = max(0, at - SNIPPET_LEAD)
    prefix = "…" if start > 0 else ""
    return f"{prefix}{body[start : start + SNIPPET_CHARS]}"


def _escape_like(value: str) -> str:
    """LIKE 的元字符转义；否则用户名里的 `%` 会变成通配符。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def tokenize(text: str) -> list[str]:
    """中文相邻两字 + 西文按词；单字中文原样保留（"我"这种也要能搜）。"""
    out: list[str] = []
    position = 0
    for match in _CJK_RUN.finditer(text):
        if match.start() > position:
            out.extend(w.lower() for w in _WORD.findall(text[position : match.start()]))
        run = match.group(0)
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i : i + 2] for i in range(len(run) - 1))
        position = match.end()
    if position < len(text):
        out.extend(w.lower() for w in _WORD.findall(text[position:]))
    return out


def _message_text(content_json: str) -> str:
    """只取用户与助手看得见的正文；工具调用参数与元数据不入索引。

    内容既可能是纯字符串，也可能是块列表（[{"type":"text","text":...}]）。
    """
    try:
        parsed = json.loads(content_json)
    except (TypeError, ValueError):
        return ""
    if isinstance(parsed, str):
        return parsed
    if isinstance(parsed, list):
        parts = [
            block.get("text", "")
            for block in parsed
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return "\n".join(p for p in parts if isinstance(p, str))
    return ""


@dataclass(frozen=True)
class Hit:
    session_id: str
    session_key: str
    entry_id: str
    role: str
    timestamp: str
    snippet: str


class SearchIndex:
    """产品自己的库里的 FTS5 索引；不往引擎会话库里建表。"""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    def init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS search_docs (
                    -- entry_id 是 32 bit 随机会话内唯一，跨会话会撞；
                    -- 单独拿它当主键会让不同会话的同 id 条目互相删掉。
                    entry_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    session_key TEXT NOT NULL,
                    role TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    body TEXT NOT NULL,
                    PRIMARY KEY (session_id, entry_id)
                )
                """
            )
            # 不用 `content=''`（contentless）：那种表不支持 DELETE，而增量补齐
            # 必须先删后插。正文只在 search_docs 里存一份，这里只存分词结果。
            conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(tokens)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS search_state (key TEXT PRIMARY KEY, value TEXT)"
            )

    def index_entries(self, rows: list[dict[str, Any]], *, session_key_of: dict[str, str]) -> int:
        """增量写入；已存在的 entry_id 先删后插，重复补齐不会产生重复结果。"""
        written = 0
        with self._connect() as conn:
            for row in rows:
                entry_id = str(row.get("entry_id") or "")
                if not entry_id:
                    continue
                body = _message_text(row.get("content_json") or "")
                session_id = str(row.get("session_id") or "")
                if not body.strip():
                    # 没有可搜正文（图片消息、纯工具调用）也要留一条"已处理"记录。
                    # 不留的话它永远不在 `indexed_ids()` 里，每次补齐都会重新占满
                    # 窗口——真库 18% 的条目属于这类，索引会因此永久停滞。
                    # 不插 FTS 行：它不该被文本搜索命中。
                    self._delete(conn, session_id, entry_id)
                    conn.execute(
                        "INSERT INTO search_docs VALUES (?, ?, ?, ?, ?, '')",
                        (
                            entry_id,
                            session_id,
                            session_key_of.get(session_id, session_id),
                            str(row.get("role") or ""),
                            str(row.get("timestamp") or ""),
                        ),
                    )
                    written += 1
                    continue
                self._delete(conn, session_id, entry_id)
                conn.execute(
                    "INSERT INTO search_docs VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        entry_id,
                        session_id,
                        session_key_of.get(session_id, session_id),
                        str(row.get("role") or ""),
                        str(row.get("timestamp") or ""),
                        body,
                    ),
                )
                conn.execute(
                    "INSERT INTO search_fts(rowid, tokens) VALUES (?, ?)",
                    (
                        self._rowid_for(conn, session_id, entry_id),
                        " ".join(tokenize(body)),
                    ),
                )
                written += 1
        return written

    @staticmethod
    def _rowid_for(conn: sqlite3.Connection, session_id: str, entry_id: str) -> int:
        row = conn.execute(
            "SELECT rowid FROM search_docs WHERE session_id = ? AND entry_id = ?",
            (session_id, entry_id),
        ).fetchone()
        return int(row[0])

    @staticmethod
    def _delete(conn: sqlite3.Connection, session_id: str, entry_id: str) -> None:
        row = conn.execute(
            "SELECT rowid FROM search_docs WHERE session_id = ? AND entry_id = ?",
            (session_id, entry_id),
        ).fetchone()
        if row is None:
            return
        rowid = int(row[0])
        conn.execute("DELETE FROM search_fts WHERE rowid = ?", (rowid,))
        conn.execute(
            "DELETE FROM search_docs WHERE session_id = ? AND entry_id = ?",
            (session_id, entry_id),
        )

    def indexed_ids(self) -> set[str]:
        with self._connect() as conn:
            return {str(r[0]) for r in conn.execute("SELECT entry_id FROM search_docs")}

    def search(
        self, query: str, *, limit: int = RESULT_LIMIT, owner: str | None = None
    ) -> list[Hit]:
        tokens = tokenize(query or "")
        if not tokens:
            return []
        # token 只可能是中文或 [0-9A-Za-z_]，引号包起来就带不出 FTS 运算符；
        # 但长度不设限时，一条十万字的输入会拼出几十万个 AND 项——白烧 CPU
        # 且卡住事件循环。截断到 32 个 token。
        expression = " AND ".join(f'"{t}"' for t in tokens[:MAX_QUERY_TOKENS])
        clauses = ["search_fts MATCH ?"]
        params: list[Any] = [expression]
        if owner is not None:
            # 归属下推成 SQL 条件。放在 Python 里后置过滤的话，别人的命中会把
            # LIMIT 占满，用户自己有命中却得到 0 条，还报告 truncated=false。
            # 前缀比较与引擎侧一致（`web:{user}:`），不会把 admin2 当成 admin。
            clauses.append("d.session_key LIKE ? ESCAPE '\\'")
            params.append(f"web:{_escape_like(owner)}:%")
        params.append(limit)
        sql = (
            "SELECT d.session_id, d.session_key, d.entry_id, d.role, d.timestamp, d.body "
            "FROM search_fts f JOIN search_docs d ON d.rowid = f.rowid "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY d.timestamp DESC LIMIT ?"
        )
        with self._connect() as conn:
            try:
                rows = conn.execute(sql, params).fetchall()
            except sqlite3.OperationalError as exc:
                message = str(exc)
                if "fts5" in message or "syntax" in message:
                    # 纯语法问题：关键词本身不合法，搜不到就是空结果。
                    return []
                # 其余（表被删、库被锁）必须留痕：静默返回空会让人以为"没有结果"，
                # 实际是索引坏了。
                logger.warning("全文检索失败：%s", exc)
                return []
        return [
            Hit(
                session_id=str(r["session_id"]),
                session_key=str(r["session_key"]),
                entry_id=str(r["entry_id"]),
                role=str(r["role"]),
                timestamp=str(r["timestamp"]),
                snippet=snippet_around(str(r["body"]), query),
            )
            for r in rows
        ]

    def rebuild(self, rows: list[dict[str, Any]], *, session_key_of: dict[str, str]) -> int:
        with self._connect() as conn:
            conn.execute("DELETE FROM search_fts")
            conn.execute("DELETE FROM search_docs")
            conn.execute("DELETE FROM search_state")
        return self.index_entries(rows, session_key_of=session_key_of)

    def watermark(self, key: str = "last_timestamp") -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM search_state WHERE key = ?", (key,)).fetchone()
        return str(row[0]) if row else None

    def set_watermark(self, value: str, key: str = "last_timestamp") -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO search_state(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
