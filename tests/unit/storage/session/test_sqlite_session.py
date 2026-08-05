"""Tests for SqliteSessionStore — persistent session storage via SQLite.

TDD RED phase: written BEFORE implementation.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from unione.models import MessageEntry, SessionEntry, SessionHeader, SessionTree
from unione.storage.session.sqlite import SqliteSessionStore


@pytest.fixture
def store(tmp_path: Path) -> SqliteSessionStore:
    return SqliteSessionStore(tmp_path / "sessions.db")


def _make_entry(entry_id: str, role: str = "user", content: str = "hello") -> MessageEntry:
    return MessageEntry(
        id=entry_id,
        parent_id=None,
        timestamp="2026-01-01T00:00:00Z",
        role=role,
        content=content,
    )


class TestSqliteSessionStore:
    async def test_load_returns_none_for_missing_session(self, store: SqliteSessionStore) -> None:
        result = await store.load("nonexistent")
        assert result is None

    async def test_save_header_then_load(self, store: SqliteSessionStore) -> None:
        header = SessionHeader(
            id="s1",
            workspace_id="ws1",
            agent_id="a1",
            session_key="sk1",
        )
        tree = SessionTree(header=header)
        await store.save_header(tree)

        result = await store.load("s1")
        assert result is not None
        assert result.header.id == "s1"
        assert result.header.workspace_id == "ws1"
        assert result.header.agent_id == "a1"

    async def test_append_entry_preserves_order(self, store: SqliteSessionStore) -> None:
        header = SessionHeader(id="s1", workspace_id="ws1", agent_id="a1", session_key="sk1")
        tree = SessionTree(header=header)
        await store.save_header(tree)

        e1 = _make_entry("e1", "user", "first")
        e2 = _make_entry("e2", "assistant", "second")
        e3 = _make_entry("e3", "user", "third")

        await store.append_entry("s1", e1, leaf_id="e1")
        await store.append_entry("s1", e2, leaf_id="e2")
        await store.append_entry("s1", e3, leaf_id="e3")

        result = await store.load("s1")
        assert result is not None
        assert result.order == ["e1", "e2", "e3"]
        assert result.leaf_id == "e3"
        assert len(result.entries) == 3

    async def test_create_new_session(self, store: SqliteSessionStore) -> None:
        tree = await store.create_new_session(
            session_key="sk1",
            workspace_id="ws1",
            agent_id="a1",
        )
        assert tree.header.id is not None
        assert tree.header.session_key == "sk1"

        current = await store.get_current_session_id("sk1")
        assert current == tree.header.id

    async def test_set_and_get_current_session_id(self, store: SqliteSessionStore) -> None:
        await store.set_current_session_id("sk1", "s1")
        result = await store.get_current_session_id("sk1")
        assert result == "s1"

    async def test_list_session_history(self, store: SqliteSessionStore) -> None:
        tree1 = await store.create_new_session("sk1", "ws1", "a1")
        e1 = _make_entry("e1", "user", "msg1")
        await store.append_entry(tree1.header.id, e1, leaf_id="e1")

        tree2 = await store.create_new_session("sk1", "ws1", "a1")
        e2 = _make_entry("e2", "user", "msg2")
        await store.append_entry(tree2.header.id, e2, leaf_id="e2")

        history = await store.list_session_history("sk1", limit=20)
        assert len(history) == 2
        # Most recent first
        assert history[0].session_id == tree2.header.id

    async def test_delete_session_removes_entries(self, store: SqliteSessionStore) -> None:
        tree = await store.create_new_session("sk1", "ws1", "a1")
        e1 = _make_entry("e1", "user", "msg1")
        await store.append_entry(tree.header.id, e1, leaf_id="e1")

        deleted = await store.delete_session(tree.header.id)
        assert deleted is True

        result = await store.load(tree.header.id)
        assert result is None

    async def test_delete_nonexistent_returns_false(self, store: SqliteSessionStore) -> None:
        deleted = await store.delete_session("nonexistent")
        assert deleted is False

    async def test_persistence_across_new_instance(self, tmp_path: Path) -> None:
        db_path = tmp_path / "sessions.db"
        store1 = SqliteSessionStore(db_path)
        tree = await store1.create_new_session("sk1", "ws1", "a1")
        e1 = _make_entry("e1", "user", "persistent message")
        await store1.append_entry(tree.header.id, e1, leaf_id="e1")

        await store1.close()

        store2 = SqliteSessionStore(db_path)
        result = await store2.load(tree.header.id)
        assert result is not None
        assert result.order == ["e1"]
        assert result.entries["e1"].content == "persistent message"

        current = await store2.get_current_session_id("sk1")
        assert current == tree.header.id
