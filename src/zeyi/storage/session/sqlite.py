"""SqliteSessionStore — persistent session storage via SQLite WAL.

Implements SessionStore Protocol using two tables:
- sessions: header metadata (id, workspace_id, agent_id, session_key, ...)
- session_entries: message entries with JSON-serialized content

Trade-off: not shared across workers (file-locked to single process).
For multi-worker, use RedisSessionStore.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import apsw

from zeyi.models import (
    MessageEntry,
    SessionEntry,
    SessionHeader,
    SessionHistorySummary,
    SessionTree,
)
from zeyi.storage.session.base import _generate_session_id


_SCHEMA_SQL = [
    """CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        session_key TEXT NOT NULL,
        parent_session TEXT,
        created_at TEXT NOT NULL,
        last_interaction_at TEXT,
        leaf_id TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS session_entries (
        session_id TEXT NOT NULL,
        entry_id TEXT NOT NULL,
        parent_id TEXT,
        timestamp TEXT NOT NULL,
        role TEXT NOT NULL,
        content_json TEXT NOT NULL,
        tool_calls_json TEXT,
        tool_call_id TEXT,
        partial INTEGER DEFAULT 0,
        metadata_json TEXT,
        sort_order INTEGER NOT NULL,
        PRIMARY KEY (session_id, entry_id),
        FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS session_current (
        session_key TEXT PRIMARY KEY,
        session_id TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS session_history (
        session_key TEXT NOT NULL,
        session_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        PRIMARY KEY (session_key, session_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_entries_session ON session_entries(session_id)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_key ON sessions(session_key)",
]


_MIGRATION_SQL = [
    "ALTER TABLE session_entries ADD COLUMN metadata_json TEXT",
]


class SqliteSessionStore:
    def __init__(self, db_path: Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = apsw.Connection(str(self._path))
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        for stmt in _SCHEMA_SQL:
            self._conn.execute(stmt)
        for stmt in _MIGRATION_SQL:
            try:
                self._conn.execute(stmt)
            except Exception:
                pass

    async def load(self, session_id: str) -> SessionTree | None:
        def _load_sync() -> SessionTree | None:
            cursor = self._conn.execute(
                "SELECT id, workspace_id, agent_id, session_key, parent_session, "
                "created_at, last_interaction_at, leaf_id FROM sessions WHERE id = ?",
                (session_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None

            header = SessionHeader(
                id=row[0],
                workspace_id=row[1],
                agent_id=row[2],
                session_key=row[3],
                parent_session=row[4],
                created_at=row[5],
                last_interaction_at=row[6],
            )

            entries: dict[str, SessionEntry] = {}
            order: list[str] = []

            entry_cursor = self._conn.execute(
                "SELECT entry_id, parent_id, timestamp, role, content_json, "
                "tool_calls_json, tool_call_id, partial, metadata_json, sort_order "
                "FROM session_entries WHERE session_id = ? ORDER BY sort_order",
                (session_id,),
            )
            for erow in entry_cursor:
                entry_id = erow[0]
                content = json.loads(erow[4])
                tool_calls = json.loads(erow[5]) if erow[5] else None
                metadata = json.loads(erow[8]) if erow[8] else None

                entry = MessageEntry(
                    id=entry_id,
                    parent_id=erow[1],
                    timestamp=erow[2],
                    role=erow[3],
                    content=content,
                    tool_calls=tool_calls,
                    tool_call_id=erow[6],
                    partial=bool(erow[7]),
                    metadata=metadata,
                )
                entries[entry_id] = entry
                order.append(entry_id)

            leaf_id = row[7]
            if not leaf_id and order:
                leaf_id = order[-1]

            return SessionTree(header=header, entries=entries, order=order, leaf_id=leaf_id)

        import asyncio

        return await asyncio.to_thread(_load_sync)

    async def save_header(self, tree: SessionTree) -> None:
        h = tree.header

        def _save_sync() -> None:
            self._conn.execute(
                "INSERT INTO sessions (id, workspace_id, agent_id, session_key, parent_session, "
                "created_at, last_interaction_at, leaf_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "workspace_id=excluded.workspace_id, agent_id=excluded.agent_id, "
                "session_key=excluded.session_key, parent_session=excluded.parent_session, "
                "last_interaction_at=excluded.last_interaction_at, leaf_id=excluded.leaf_id",
                (
                    h.id,
                    h.workspace_id,
                    h.agent_id,
                    h.session_key,
                    h.parent_session,
                    h.created_at,
                    h.last_interaction_at,
                    tree.leaf_id,
                ),
            )

        import asyncio

        await asyncio.to_thread(_save_sync)

    async def append_entry(self, session_id: str, entry: SessionEntry, leaf_id: str) -> None:
        def _append_sync() -> None:
            cursor = self._conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM session_entries WHERE session_id = ?",
                (session_id,),
            )
            next_order = cursor.fetchone()[0]

            content_json = json.dumps(entry.content, ensure_ascii=False)
            tool_calls_json = json.dumps(entry.tool_calls) if entry.tool_calls else None
            metadata_json = json.dumps(entry.metadata, ensure_ascii=False) if entry.metadata else None

            self._conn.execute(
                "INSERT INTO session_entries "
                "(session_id, entry_id, parent_id, timestamp, role, content_json, "
                "tool_calls_json, tool_call_id, partial, metadata_json, sort_order) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(session_id, entry_id) DO UPDATE SET "
                "parent_id=excluded.parent_id, timestamp=excluded.timestamp, "
                "role=excluded.role, content_json=excluded.content_json, "
                "tool_calls_json=excluded.tool_calls_json, "
                "tool_call_id=excluded.tool_call_id, partial=excluded.partial, "
                "metadata_json=excluded.metadata_json, "
                "sort_order=excluded.sort_order",
                (
                    session_id,
                    entry.id,
                    entry.parent_id,
                    entry.timestamp,
                    entry.role,
                    content_json,
                    tool_calls_json,
                    getattr(entry, "tool_call_id", None),
                    1 if getattr(entry, "partial", False) else 0,
                    metadata_json,
                    next_order,
                ),
            )

            self._conn.execute(
                "UPDATE sessions SET leaf_id = ? WHERE id = ?",
                (leaf_id, session_id),
            )

        import asyncio

        await asyncio.to_thread(_append_sync)

    async def get_current_session_id(self, session_key: str) -> str | None:
        def _get_sync() -> str | None:
            cursor = self._conn.execute(
                "SELECT session_id FROM session_current WHERE session_key = ?",
                (session_key,),
            )
            row = cursor.fetchone()
            return row[0] if row else None

        import asyncio

        return await asyncio.to_thread(_get_sync)

    async def set_current_session_id(self, session_key: str, session_id: str) -> None:
        def _set_sync() -> None:
            self._conn.execute(
                "INSERT INTO session_current (session_key, session_id) VALUES (?, ?) "
                "ON CONFLICT(session_key) DO UPDATE SET session_id=excluded.session_id",
                (session_key, session_id),
            )
            self._conn.execute(
                "INSERT INTO session_history (session_key, session_id, created_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(session_key, session_id) DO UPDATE SET created_at=excluded.created_at",
                (session_key, session_id, time.time()),
            )

        import asyncio

        await asyncio.to_thread(_set_sync)

    async def create_new_session(
        self,
        session_key: str,
        workspace_id: str,
        agent_id: str,
        parent_session_id: str | None = None,
    ) -> SessionTree:
        session_id = _generate_session_id(session_key)
        header = SessionHeader(
            id=session_id,
            workspace_id=workspace_id,
            agent_id=agent_id,
            session_key=session_key,
            parent_session=parent_session_id,
        )
        tree = SessionTree(header=header)
        await self.save_header(tree)
        await self.set_current_session_id(session_key, session_id)
        return tree

    async def list_session_history(
        self, session_key: str, limit: int = 20
    ) -> list[SessionHistorySummary]:
        def _list_sync() -> list[SessionHistorySummary]:
            cursor = self._conn.execute(
                "SELECT session_id, created_at FROM session_history "
                "WHERE session_key = ? ORDER BY created_at DESC LIMIT ?",
                (session_key, limit),
            )
            results: list[SessionHistorySummary] = []
            for row in cursor:
                sid = row[0]
                hdr_cursor = self._conn.execute(
                    "SELECT created_at, last_interaction_at, parent_session FROM sessions WHERE id = ?",
                    (sid,),
                )
                hdr_row = hdr_cursor.fetchone()
                if hdr_row is None:
                    results.append(
                        SessionHistorySummary(
                            session_id=sid,
                            created_at="",
                            message_count=0,
                            last_message_at=None,
                            parent_session_id=None,
                        )
                    )
                    continue

                msg_cursor = self._conn.execute(
                    "SELECT COUNT(*) FROM session_entries WHERE session_id = ? AND role = 'user'",
                    (sid,),
                )
                msg_count = msg_cursor.fetchone()[0]

                results.append(
                    SessionHistorySummary(
                        session_id=sid,
                        created_at=hdr_row[0] or "",
                        message_count=msg_count,
                        last_message_at=hdr_row[1],
                        parent_session_id=hdr_row[2],
                    )
                )
            return results

        import asyncio

        return await asyncio.to_thread(_list_sync)

    async def delete_session(self, session_id: str) -> bool:
        def _delete_sync() -> bool:
            cursor = self._conn.execute(
                "SELECT session_key FROM sessions WHERE id = ?", (session_id,)
            )
            row = cursor.fetchone()
            if row is None:
                return False
            session_key = row[0]

            self._conn.execute("DELETE FROM session_entries WHERE session_id = ?", (session_id,))
            self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            self._conn.execute(
                "DELETE FROM session_history WHERE session_id = ?", (session_id,)
            )

            if session_key:
                current = self._conn.execute(
                    "SELECT session_id FROM session_current WHERE session_key = ?",
                    (session_key,),
                ).fetchone()
                if current and current[0] == session_id:
                    self._conn.execute(
                        "DELETE FROM session_current WHERE session_key = ?", (session_key,)
                    )
            return True

        import asyncio

        return await asyncio.to_thread(_delete_sync)

    async def close(self) -> None:
        import asyncio

        def _close_sync() -> None:
            self._conn.close()

        await asyncio.to_thread(_close_sync)
