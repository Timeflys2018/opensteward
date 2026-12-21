"""首次设置接口：登录页据此决定显示「创建管理员账号」还是普通登录。

这组断言盯三件事：
- 没设置过时，设置页能工作；设置完立刻能用新账号登录（不必重启）。
- 设置过一次以后不能再被匿名重置（409）。
- 用户名改了以后，当前进程里的「所有者」也要跟着换，否则新名字的记忆会掉进 guest。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from opensteward.credentials import apply_credentials
from zeyi.channels.web.auth_routes import auth_router
from zeyi.infra.settings import Settings
from zeyi.memory_scope import OwnerSpec

PASSWORD = "alice-strong-pass"


def _make_app(
    tmp_path: Path, *, config_body: dict[str, Any] | None = None
) -> tuple[TestClient, Settings, Path, Path]:
    from opensteward.auth_routes import router

    root = tmp_path / "data"
    root.mkdir()
    payload: dict[str, Any] = {"dataRoot": str(root)}
    if config_body:
        payload.update(config_body)
    settings = Settings.model_validate(payload)
    settings.channels.web.enabled = True
    config_path = tmp_path / "opensteward.json"
    config_path.write_text(json.dumps(payload), encoding="utf-8")

    apply_credentials(settings)

    app = FastAPI()
    app.include_router(router)
    app.include_router(auth_router)
    app.state.settings = settings
    app.state.web_settings = settings.channels.web
    app.state.config_path = config_path
    app.state.owner = OwnerSpec(
        web_user_ids=frozenset(user.id for user in settings.channels.web.users),
        identity="me",
    )
    return TestClient(app), settings, root, config_path


class TestSetupStatus:
    def test_fresh_install_needs_setup(self, tmp_path: Path) -> None:
        client, *_ = _make_app(tmp_path)

        response = client.get("/api/auth/setup")

        assert response.status_code == 200
        assert response.json() == {"needs_setup": True}

    def test_after_setup_it_no_longer_needs_setup(self, tmp_path: Path) -> None:
        client, *_ = _make_app(tmp_path)
        client.post("/api/auth/setup", json={"user_id": "alice", "password": PASSWORD})

        response = client.get("/api/auth/setup")

        assert response.json() == {"needs_setup": False}

    def test_real_user_in_config_means_no_setup_page(self, tmp_path: Path) -> None:
        client, *_ = _make_app(
            tmp_path,
            config_body={
                "channels": {
                    "web": {
                        "enabled": True,
                        "users": [
                            {"id": "bob", "password": "bob-own-secret", "role": "admin"}
                        ],
                    }
                }
            },
        )

        assert client.get("/api/auth/setup").json() == {"needs_setup": False}


class TestSetupSubmit:
    def test_sets_account_and_writes_only_a_hash(self, tmp_path: Path) -> None:
        client, settings, root, _ = _make_app(tmp_path)

        response = client.post(
            "/api/auth/setup", json={"user_id": "alice", "password": PASSWORD}
        )

        assert response.status_code == 200
        assert response.json()["user_id"] == "alice"
        assert [u.id for u in settings.channels.web.users] == ["alice"]
        stored = (root / "credentials" / "web.json").read_text(encoding="utf-8")
        assert PASSWORD not in stored
        assert PASSWORD not in response.text

    def test_new_account_can_log_in_immediately(self, tmp_path: Path) -> None:
        client, *_ = _make_app(tmp_path)
        client.post("/api/auth/setup", json={"user_id": "alice", "password": PASSWORD})

        response = client.post(
            "/api/auth/token", json={"user_id": "alice", "password": PASSWORD}
        )

        assert response.status_code == 200
        assert response.json()["user_id"] == "alice"

    def test_second_setup_is_rejected(self, tmp_path: Path) -> None:
        client, *_ = _make_app(tmp_path)
        client.post("/api/auth/setup", json={"user_id": "alice", "password": PASSWORD})

        response = client.post(
            "/api/auth/setup", json={"user_id": "mallory", "password": "another-strong-pass"}
        )

        assert response.status_code == 409

    def test_setup_is_rejected_when_config_defines_real_users(self, tmp_path: Path) -> None:
        client, *_ = _make_app(
            tmp_path,
            config_body={
                "channels": {
                    "web": {
                        "enabled": True,
                        "users": [
                            {"id": "bob", "password": "bob-own-secret", "role": "admin"}
                        ],
                    }
                }
            },
        )

        response = client.post(
            "/api/auth/setup", json={"user_id": "alice", "password": PASSWORD}
        )

        assert response.status_code == 409

    def test_short_password_is_rejected_and_state_stays_unset(self, tmp_path: Path) -> None:
        client, *_ = _make_app(tmp_path)

        response = client.post(
            "/api/auth/setup", json={"user_id": "alice", "password": "short"}
        )

        assert response.status_code == 400
        assert "8" in response.json()["detail"]
        assert client.get("/api/auth/setup").json() == {"needs_setup": True}

    def test_bad_username_is_rejected(self, tmp_path: Path) -> None:
        client, *_ = _make_app(tmp_path)

        response = client.post(
            "/api/auth/setup", json={"user_id": "a:b", "password": PASSWORD}
        )

        assert response.status_code == 400
        assert client.get("/api/auth/setup").json() == {"needs_setup": True}

    def test_setup_updates_the_live_owner(self, tmp_path: Path) -> None:
        client, *_ = _make_app(tmp_path)
        assert client.app.state.owner.web_user_ids == frozenset({"admin"})  # type: ignore[attr-defined]

        client.post("/api/auth/setup", json={"user_id": "alice", "password": PASSWORD})

        assert client.app.state.owner.web_user_ids == frozenset({"alice"})  # type: ignore[attr-defined]

    def test_explicit_owner_user_ids_are_rewritten_in_config(self, tmp_path: Path) -> None:
        client, settings, _, config_path = _make_app(
            tmp_path, config_body={"owner": {"webUserIds": ["admin"]}}
        )

        response = client.post(
            "/api/auth/setup", json={"user_id": "alice", "password": PASSWORD}
        )

        assert response.status_code == 200
        saved = json.loads(config_path.read_text(encoding="utf-8"))
        assert saved["owner"]["webUserIds"] == ["alice"]
        assert settings.owner.web_user_ids == ["alice"]
