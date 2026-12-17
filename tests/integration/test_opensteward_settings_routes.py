"""设置接口：能填、能存、能如实说出"现在能不能用"。

这一层最容易假绿的是密钥：把 `appSecret` 写进主配置、再原样回显，
所有断言都能通过，而产品已经泄露了用户凭据。所以这里的断言盯着
"主配置里有没有那串内容"和"响应里有没有那串内容"。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from opensteward.status.settings_routes import router


@pytest.fixture()
def env(tmp_path: Path) -> dict[str, Any]:
    from zeyi.channels.web.auth import create_jwt

    data_root = tmp_path / "data"
    data_root.mkdir()
    config_path = tmp_path / "opensteward.json"
    config_path.write_text(
        json.dumps({"channels": {"feishu": {"appId": "", "appSecret": ""}}}, ensure_ascii=False),
        encoding="utf-8",
    )

    app = FastAPI()
    app.include_router(router)
    app.state.data_root = data_root
    app.state.config_path = config_path
    secret = "test-secret"
    app.state.web_settings = type("W", (), {"jwt_secret": secret})()

    return {
        "client": TestClient(app),
        "config": config_path,
        "data_root": data_root,
        "token": create_jwt("admin", secret),
    }


def _auth(env: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {env['token']}"}


def _feishu(env: dict[str, Any]) -> dict[str, Any]:
    body = env["client"].get("/api/settings/connectors", headers=_auth(env)).json()
    return next(c for c in body if c["id"] == "feishu")


class TestAuth:
    def test_missing_token_is_401_json(self, env: dict[str, Any]) -> None:
        response = env["client"].get("/api/settings/connectors")

        assert response.status_code == 401
        assert "application/json" in response.headers["content-type"]

    def test_save_requires_token(self, env: dict[str, Any]) -> None:
        response = env["client"].post(
            "/api/settings/connectors/feishu", json={"values": {"channels.feishu.appId": "x"}}
        )

        assert response.status_code == 401


class TestRead:
    def test_fields_come_from_connector_yaml(self, env: dict[str, Any]) -> None:
        feishu = _feishu(env)

        paths = [f["path"] for f in feishu["fields"]]
        assert paths == [
            "channels.feishu.appId",
            "channels.feishu.appSecret",
            "channels.feishu.enabled",
        ]
        kinds = {f["path"]: f["kind"] for f in feishu["fields"]}
        assert kinds["channels.feishu.appSecret"] == "secret"
        assert kinds["channels.feishu.enabled"] == "bool"

    def test_secret_value_is_never_returned(self, env: dict[str, Any]) -> None:
        secret_field = next(
            f for f in _feishu(env)["fields"] if f["path"] == "channels.feishu.appSecret"
        )

        assert secret_field["value"] is None
        assert secret_field["is_set"] is False

    def test_unavailable_reason_names_the_missing_config(self, env: dict[str, Any]) -> None:
        feishu = _feishu(env)

        assert feishu["available"] is False
        assert feishu["unavailable_reason"] == "missing-config:channels.feishu.appId"


class TestSave:
    def test_secret_lands_in_secrets_dir_not_main_config(self, env: dict[str, Any]) -> None:
        response = env["client"].post(
            "/api/settings/connectors/feishu",
            json={"values": {"channels.feishu.appSecret": "topsecret"}},
            headers=_auth(env),
        )

        assert response.status_code == 200
        assert "topsecret" not in response.text
        assert "topsecret" not in env["config"].read_text(encoding="utf-8")
        stored = env["data_root"] / "secrets" / "feishu-appSecret"
        assert stored.read_text(encoding="utf-8") == "topsecret\n"
        assert stored.stat().st_mode & 0o777 == 0o600

    def test_saved_secret_reports_set_without_echoing_it(self, env: dict[str, Any]) -> None:
        env["client"].post(
            "/api/settings/connectors/feishu",
            json={"values": {"channels.feishu.appSecret": "topsecret"}},
            headers=_auth(env),
        )

        field = next(
            f for f in _feishu(env)["fields"] if f["path"] == "channels.feishu.appSecret"
        )
        assert field["is_set"] is True
        assert field["value"] is None

    def test_both_credentials_make_connector_available(self, env: dict[str, Any]) -> None:
        env["client"].post(
            "/api/settings/connectors/feishu",
            json={
                "values": {
                    "channels.feishu.appId": "cli_123",
                    "channels.feishu.appSecret": "topsecret",
                }
            },
            headers=_auth(env),
        )

        feishu = _feishu(env)
        assert feishu["available"] is True
        assert feishu["unavailable_reason"] is None

    def test_inbound_capability_still_blocked_until_enabled(self, env: dict[str, Any]) -> None:
        """凭据齐了但入站开关没开：主动发送可用，接收不可用。

        这正是飞书那处分级矛盾的修复点——不能因为连接器整体可用，
        就让"能收消息"也显示成可用。
        """
        env["client"].post(
            "/api/settings/connectors/feishu",
            json={
                "values": {
                    "channels.feishu.appId": "cli_123",
                    "channels.feishu.appSecret": "topsecret",
                }
            },
            headers=_auth(env),
        )

        caps = {c["name"]: c for c in _feishu(env)["capabilities"]}
        assert caps["发送消息（单聊与群聊）"]["available"] is True
        assert caps["接收用户消息（入站）"]["available"] is False
        assert caps["接收用户消息（入站）"]["reason"] == "missing-config:channels.feishu.enabled"

    def test_enabling_switch_flips_inbound_capability(self, env: dict[str, Any]) -> None:
        env["client"].post(
            "/api/settings/connectors/feishu",
            json={
                "values": {
                    "channels.feishu.appId": "cli_123",
                    "channels.feishu.appSecret": "topsecret",
                    "channels.feishu.enabled": True,
                }
            },
            headers=_auth(env),
        )

        caps = {c["name"]: c for c in _feishu(env)["capabilities"]}
        assert caps["接收用户消息（入站）"]["available"] is True

    def test_undeclared_path_is_rejected(self, env: dict[str, Any]) -> None:
        response = env["client"].post(
            "/api/settings/connectors/feishu",
            json={"values": {"server.port": 9999}},
            headers=_auth(env),
        )

        assert response.status_code == 400
        assert "server.port" in response.json()["detail"]
        written = json.loads(env["config"].read_text(encoding="utf-8"))
        assert "server" not in written, "被拒的写入不能半落地"

    def test_empty_secret_submit_does_not_erase_existing(self, env: dict[str, Any]) -> None:
        """保存别的字段时把密钥框留空，不能等于把密钥删了。"""
        env["client"].post(
            "/api/settings/connectors/feishu",
            json={"values": {"channels.feishu.appSecret": "topsecret"}},
            headers=_auth(env),
        )
        env["client"].post(
            "/api/settings/connectors/feishu",
            json={"values": {"channels.feishu.appId": "cli_123", "channels.feishu.appSecret": ""}},
            headers=_auth(env),
        )

        field = next(
            f for f in _feishu(env)["fields"] if f["path"] == "channels.feishu.appSecret"
        )
        assert field["is_set"] is True

    def test_unknown_connector_is_404(self, env: dict[str, Any]) -> None:
        response = env["client"].post(
            "/api/settings/connectors/nosuch",
            json={"values": {}},
            headers=_auth(env),
        )

        assert response.status_code == 404

    def test_broken_config_file_reports_reason(self, env: dict[str, Any]) -> None:
        env["config"].write_text("{ this is not json", encoding="utf-8")

        response = env["client"].get("/api/settings/connectors", headers=_auth(env))

        assert response.status_code == 500
        assert "配置文件无法读取" in response.json()["detail"]
