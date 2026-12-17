"""补齐器：只补新增、重复不重复、且绝不改动引擎的库。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from opensteward.search.index import SearchIndex
from opensteward.search.sync import sync


def _make_sessions_db(path: Path, rows: list[tuple[str, str, str, str, str]]) -> Path:
    conn = sqlite3.connect(path)
    # 与引擎真实结构一致：归属看 session_key，不是 workspace_id。
    conn.execute(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, "
        "session_key TEXT NOT NULL)"
    )
    conn.execute(
        """
        CREATE TABLE session_entries (
            session_id TEXT, entry_id TEXT, parent_id TEXT, timestamp TEXT,
            role TEXT, content_json TEXT, tool_calls_json TEXT, tool_call_id TEXT,
            partial INTEGER, metadata_json TEXT, sort_order INTEGER
        )
        """
    )
    conn.execute("INSERT INTO sessions VALUES ('s1', 'admin', 'web:admin:main')")
    for session_id, entry_id, role, timestamp, text in rows:
        conn.execute(
            "INSERT INTO session_entries(session_id, entry_id, role, timestamp, content_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, entry_id, role, timestamp, json.dumps(text, ensure_ascii=False)),
        )
    conn.commit()
    conn.close()
    return path


@pytest.fixture()
def setup(tmp_path: Path) -> tuple[SearchIndex, Path]:
    sessions = _make_sessions_db(
        tmp_path / "sessions.db",
        [
            ("s1", "e1", "user", "2026-12-01T00:00:00+00:00", "我喜欢手冲咖啡"),
            ("s1", "e2", "assistant", "2026-12-02T00:00:00+00:00", "记住了，不加糖"),
        ],
    )
    index = SearchIndex(tmp_path / "search.db")
    index.init()
    return index, sessions


class TestSync:
    def test_indexes_all_on_first_run(self, setup: tuple[SearchIndex, Path]) -> None:
        index, sessions = setup

        result = sync(index, sessions)

        assert result.indexed == 2
        assert [h.entry_id for h in index.search("咖啡")] == ["e1"]

    def test_only_new_entries_on_second_run(self, setup: tuple[SearchIndex, Path]) -> None:
        index, sessions = setup
        sync(index, sessions)

        result = sync(index, sessions)

        assert result.indexed == 0, "已经索引过的不该重复处理"

    def test_new_message_is_picked_up(self, setup: tuple[SearchIndex, Path]) -> None:
        index, sessions = setup
        sync(index, sessions)
        conn = sqlite3.connect(sessions)
        conn.execute(
            "INSERT INTO session_entries(session_id, entry_id, role, timestamp, content_json) "
            "VALUES ('s1', 'e3', 'user', '2026-12-03T00:00:00+00:00', ?)",
            (json.dumps("明天天气如何", ensure_ascii=False),),
        )
        conn.commit()
        conn.close()

        result = sync(index, sessions)

        assert result.indexed == 1
        assert [h.entry_id for h in index.search("天气")] == ["e3"]

    def test_session_key_is_carried(self, setup: tuple[SearchIndex, Path]) -> None:
        index, sessions = setup

        sync(index, sessions)

        assert index.search("咖啡")[0].session_key == "web:admin:main"

    def test_engine_db_schema_is_untouched(self, setup: tuple[SearchIndex, Path]) -> None:
        """索引绝不能往引擎库建表、加列或建触发器。"""
        index, sessions = setup
        before = sqlite3.connect(sessions).execute(
            "SELECT name, type FROM sqlite_master ORDER BY name"
        ).fetchall()

        sync(index, sessions)

        after = sqlite3.connect(sessions).execute(
            "SELECT name, type FROM sqlite_master ORDER BY name"
        ).fetchall()
        assert after == before

    def test_rebuild_replaces_everything(self, setup: tuple[SearchIndex, Path]) -> None:
        index, sessions = setup
        sync(index, sessions)

        result = sync(index, sessions, rebuild=True)

        assert result.indexed == 2
        assert len(index.search("咖啡")) == 1

    def test_missing_sessions_db_reports_not_raises(self, tmp_path: Path) -> None:
        index = SearchIndex(tmp_path / "search.db")
        index.init()

        result = sync(index, tmp_path / "absent.db")

        assert result.indexed == 0
        assert result.error

    def test_unknown_schema_is_reported_not_raised(self, tmp_path: Path) -> None:
        """上游换了表结构也只该是"现在补不了"，不能让服务起不来。"""
        broken = tmp_path / "broken.db"
        conn = sqlite3.connect(broken)
        conn.execute("CREATE TABLE something_else (x TEXT)")
        conn.commit()
        conn.close()
        index = SearchIndex(tmp_path / "search.db")
        index.init()

        result = sync(index, broken)

        assert result.indexed == 0
        assert result.error


class TestWindowDoesNotFreeze:
    """补齐窗口不能停在最新一批。

    `ORDER BY timestamp DESC LIMIT 200` 之后在 Python 里丢已索引的，窗口就永远
    停在最新的 200 条——索引从此不再增长，而界面上只表现为"老消息搜不到"。
    真机复现：连跑 4 次，indexed 依次 170/0/0/0。
    """

    def _add(self, path: Path, entry_id: str, timestamp: str, text: str) -> None:
        conn = sqlite3.connect(path)
        conn.execute(
            "INSERT INTO session_entries(session_id, entry_id, role, timestamp, content_json) "
            "VALUES ('s1', ?, 'user', ?, ?)",
            (entry_id, timestamp, json.dumps(text, ensure_ascii=False)),
        )
        conn.commit()
        conn.close()

    def test_older_unindexed_message_is_still_picked_up(
        self, setup: tuple[SearchIndex, Path]
    ) -> None:
        index, sessions = setup
        # 先把窗口塞满更新的消息
        for i in range(30):
            self._add(sessions, f"new{i:02d}", f"2026-12-05T{i:02d}:00:00+00:00", "咖啡")
        sync(index, sessions, limit=30)
        # 再放一条更旧的
        self._add(sessions, "ancient", "2020-01-01T00:00:00+00:00", "很老的记忆")

        result = sync(index, sessions, limit=30)

        # 夹具自带 2 条，加上这条更旧的一共 3 条；关键是**更旧的那条也在里面**。
        assert result.indexed == 3
        assert [h.entry_id for h in index.search("很老的记忆")] == ["ancient"]

    def test_all_entries_reachable_across_calls(self, setup: tuple[SearchIndex, Path]) -> None:
        index, sessions = setup
        for i in range(25):
            self._add(sessions, f"m{i:02d}", f"2026-12-06T{i:02d}:00:00+00:00", f"第{i}条咖啡")

        total = 0
        for _ in range(10):
            total += sync(index, sessions, limit=5).indexed

        assert total >= 25, f"分页补齐应最终覆盖全部，实际只补了 {total}"


class TestTextlessEntriesDoNotStallFill:
    """没有可搜正文的条目不能把补齐窗口堵死。

    真库 18% 的条目是图片消息或纯工具调用。只"跳过"不留痕的话，它们永远不在
    `indexed_ids()` 里，于是每次补齐都重新占满 200 的窗口——索引最终彻底停滞，
    而界面上只表现为"补不完"。
    """

    def _add(self, path: Path, entry_id: str, timestamp: str, content: object) -> None:
        conn = sqlite3.connect(path)
        conn.execute(
            "INSERT INTO session_entries(session_id, entry_id, role, timestamp, content_json) "
            "VALUES ('s1', ?, 'user', ?, ?)",
            (entry_id, timestamp, json.dumps(content, ensure_ascii=False)),
        )
        conn.commit()
        conn.close()

    def test_textless_backlog_does_not_block_later_entries(
        self, setup: tuple[SearchIndex, Path]
    ) -> None:
        index, sessions = setup
        # 300 条无正文的图片消息，全部比可索引的更旧
        for i in range(300):
            self._add(sessions, f"img{i:03d}", f"2020-01-01T{i // 60:02d}:{i % 60:02d}:00+00:00",
                      [{"type": "image", "source": {"data": "x"}}])
        # 一条可索引的，排在它们之后；用夹具里不存在的词，避免误命中
        self._add(sessions, "real", "2026-12-07T00:00:00+00:00", "这里有关键词区块链")

        for _ in range(10):
            sync(index, sessions, limit=100)

        assert [h.entry_id for h in index.search("区块链")] == ["real"], (
            "300 条无正文条目把窗口堵死后，后面的可索引消息就永远补不上了"
        )
