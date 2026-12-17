"""搜索接口：只搜得到自己的消息，搜不到是空结果不是错误。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from opensteward.search.index import SearchIndex
from opensteward.status.search_routes import router


def _sessions_db(path: Path) -> Path:
    conn = sqlite3.connect(path)
    # 与引擎真实结构一致：session_key 存在但常规对话路径**不写**（真库 22/26 为空），
    # 归属只能靠 session_id 本身。用假 schema（把键塞进 workspace_id）会让
    # "空会话键"这个真实形态永远测不到。
    conn.execute(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, "
        "session_key TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE session_entries (session_id TEXT, entry_id TEXT, parent_id TEXT, "
        "timestamp TEXT, role TEXT, content_json TEXT, tool_calls_json TEXT, "
        "tool_call_id TEXT, partial INTEGER, metadata_json TEXT, sort_order INTEGER)"
    )
    conn.execute(
        "INSERT INTO sessions VALUES ('web:admin:main', 'default', '')"
    )
    conn.execute("INSERT INTO sessions VALUES ('web:bob:main', 'default', '')")
    conn.execute(
        "INSERT INTO session_entries(session_id, entry_id, role, timestamp, content_json) "
        "VALUES ('web:admin:main', 'e1', 'user', '2026-12-01T00:00:00+00:00', ?)",
        (json.dumps("我喜欢手冲咖啡", ensure_ascii=False),),
    )
    conn.execute(
        "INSERT INTO session_entries(session_id, entry_id, role, timestamp, content_json) "
        "VALUES ('web:bob:main', 'e2', 'user', '2026-12-02T00:00:00+00:00', ?)",
        (json.dumps("鲍勃也喜欢咖啡", ensure_ascii=False),),
    )
    conn.commit()
    conn.close()
    return path


@pytest.fixture()
def env(tmp_path: Path) -> dict[str, Any]:
    from zeyi.channels.web.auth import create_jwt

    sessions = _sessions_db(tmp_path / "sessions.db")
    search_db = tmp_path / "search.db"
    SearchIndex(search_db).init()

    app = FastAPI()
    app.include_router(router)
    app.state.search_db = search_db
    app.state.sessions_db = sessions
    secret = "test-secret"
    app.state.web_settings = type("W", (), {"jwt_secret": secret})()

    return {
        "client": TestClient(app),
        "tokens": {u: create_jwt(u, secret) for u in ("admin", "bob")},
    }


def _auth(env: dict[str, Any], user: str = "admin") -> dict[str, str]:
    return {"Authorization": f"Bearer {env['tokens'][user]}"}


class TestSearch:
    def test_requires_token(self, env: dict[str, Any]) -> None:
        response = env["client"].get("/api/search", params={"q": "咖啡"})

        assert response.status_code == 401
        assert "application/json" in response.headers["content-type"]

    def test_finds_own_message(self, env: dict[str, Any]) -> None:
        body = env["client"].get("/api/search", params={"q": "咖啡"}, headers=_auth(env)).json()

        ids = [h["entry_id"] for h in body["hits"]]
        assert ids == ["e1"], "只该看到自己的消息"

    def test_other_users_message_is_invisible(self, env: dict[str, Any]) -> None:
        bob = env["client"].get("/api/search", params={"q": "咖啡"}, headers=_auth(env, "bob")).json()
        admin = env["client"].get("/api/search", params={"q": "咖啡"}, headers=_auth(env)).json()

        assert [h["entry_id"] for h in bob["hits"]] == ["e2"]
        assert "e2" not in [h["entry_id"] for h in admin["hits"]]

    def test_hit_carries_navigation_info(self, env: dict[str, Any]) -> None:
        hit = env["client"].get("/api/search", params={"q": "咖啡"}, headers=_auth(env)).json()["hits"][0]

        assert hit["session_key"] == "web:admin:main"
        assert hit["role"] == "user"
        assert hit["timestamp"]

    def test_no_match_is_empty_not_error(self, env: dict[str, Any]) -> None:
        response = env["client"].get("/api/search", params={"q": "区块链"}, headers=_auth(env))

        assert response.status_code == 200
        assert response.json()["hits"] == []

    def test_empty_query_is_empty(self, env: dict[str, Any]) -> None:
        response = env["client"].get("/api/search", params={"q": ""}, headers=_auth(env))

        assert response.status_code == 200
        assert response.json()["hits"] == []

    def test_limit_is_capped(self, env: dict[str, Any]) -> None:
        response = env["client"].get(
            "/api/search", params={"q": "咖啡", "limit": 9999}, headers=_auth(env)
        )

        assert response.status_code == 422, "超过上限的 limit 应被拒绝而不是静默放大"

    def test_result_reports_truncation(self, env: dict[str, Any]) -> None:
        body = env["client"].get(
            "/api/search", params={"q": "咖啡", "limit": 1}, headers=_auth(env)
        ).json()

        assert "truncated" in body


class TestEmptySessionKey:
    """真库里 22/26 个会话的 session_key 是空串；用 `.get(sid, sid)` 的默认值
    永远不生效（键存在、值为空），归属过滤会把几乎所有内容滤掉。"""

    def test_empty_session_key_falls_back_to_session_id(self, env: dict[str, Any]) -> None:
        body = env["client"].get("/api/search", params={"q": "咖啡"}, headers=_auth(env)).json()

        assert [h["entry_id"] for h in body["hits"]] == ["e1"], "空会话键的会话必须仍然可搜到"


class TestOwnerFilterIsPushedDown:
    def test_other_users_hits_do_not_starve_mine(self, tmp_path: Path) -> None:
        """别人的命中把 LIMIT 占满时，用户自己有命中却得到 0 条、还报 truncated=false。

        后置过滤的典型失败：先取全局最新 N 条，再按归属筛。
        """
        from opensteward.search.index import SearchIndex
        from opensteward.status.search_routes import router
        from zeyi.channels.web.auth import create_jwt

        sessions = tmp_path / "sessions.db"
        conn = sqlite3.connect(sessions)
        conn.execute(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, "
            "session_key TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE session_entries (session_id TEXT, entry_id TEXT, parent_id TEXT, "
            "timestamp TEXT, role TEXT, content_json TEXT, tool_calls_json TEXT, "
            "tool_call_id TEXT, partial INTEGER, metadata_json TEXT, sort_order INTEGER)"
        )
        conn.execute("INSERT INTO sessions VALUES ('web:bob:main', 'default', '')")
        conn.execute("INSERT INTO sessions VALUES ('web:admin:main', 'default', '')")
        # bob 有 120 条更新的命中；admin 只有一条更旧的
        for i in range(120):
            conn.execute(
                "INSERT INTO session_entries(session_id, entry_id, role, timestamp, content_json) "
                "VALUES ('web:bob:main', ?, 'user', ?, ?)",
                (f"b{i:03d}", f"2026-12-07T02:{i // 60:02d}:{i % 60:02d}+00:00",
                 json.dumps("咖啡", ensure_ascii=False)),
            )
        conn.execute(
            "INSERT INTO session_entries(session_id, entry_id, role, timestamp, content_json) "
            "VALUES ('web:admin:main', 'mine', 'user', '2026-12-01T00:00:00+00:00', ?)",
            (json.dumps("咖啡", ensure_ascii=False),),
        )
        conn.commit()
        conn.close()

        search_db = tmp_path / "search.db"
        SearchIndex(search_db).init()
        app = FastAPI()
        app.include_router(router)
        app.state.search_db = search_db
        app.state.sessions_db = sessions
        secret = "test-secret"
        app.state.web_settings = type("W", (), {"jwt_secret": secret})()

        client = TestClient(app)
        body = client.get(
            "/api/search",
            params={"q": "咖啡", "limit": 10},
            headers={"Authorization": f"Bearer {create_jwt('admin', secret)}"},
        ).json()

        assert [h["entry_id"] for h in body["hits"]] == ["mine"], "自己的命中不能被别人的挤掉"
