from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from zeyi.app import create_app
from zeyi.infra.settings import Settings


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    # 数据根默认 ~/.opensteward，而它会派生会话库路径；测试必须把 HOME 指到 tmp，
    # 否则 create_app() 会往真实家目录写 sessions.db。
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))


def test_health_endpoint_returns_ok() -> None:
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"


def test_session_store_on_app_state_persists_by_default(tmp_path) -> None:
    # 默认必须落盘：内存后端意味着进程重启丢光对话历史。
    assert Settings().storage.session_backend == "sqlite"

    app = create_app()
    with TestClient(app):
        store = app.state.session_store

    assert type(store).__name__ == "SqliteSessionStore"
    assert (tmp_path / ".opensteward" / "sessions" / "sessions.db").exists(), (
        "会话库没有落在数据根下"
    )


def test_health_includes_storage_type() -> None:
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/health")
    data = response.json()
    assert "storage" in data
    assert "SqliteSessionStore" in data["storage"]
