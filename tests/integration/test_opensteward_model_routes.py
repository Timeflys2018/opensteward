"""模型设置接口：用户填自己的 API Key，不必改配置文件、也不必重启。

这组断言盯四件事：
- 密钥只写进 secrets 文件（0600），主配置里只有 `{file:...}` 引用，响应不回显密钥。
- 保存后**当前进程立刻可用**：`settings` 与运行中的 LLM 客户端认到新值。
- 写出的配置下次启动仍能装载（`load()` 能把引用解开、默认模型已声明）。
- 参数不合法时 400 且磁盘不动。
"""

from __future__ import annotations

import json
import stat
import types
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from opensteward.status.settings_routes import router

JWT_SECRET = "test-secret"
API_KEY = "sk-user-own-key-123"


@pytest.fixture(autouse=True)
def _no_env_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)


def _make_env(
    tmp_path: Path, *, extra_config: dict[str, Any] | None = None
) -> dict[str, Any]:
    from zeyi.channels.web.auth import create_jwt

    data_root = tmp_path / "data"
    data_root.mkdir()
    config_path = tmp_path / "opensteward.json"
    payload: dict[str, Any] = {
        "dataRoot": str(data_root),
        "channels": {"web": {"enabled": True}},
    }
    if extra_config:
        payload.update(extra_config)
    config_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    from opensteward.settings import load

    settings = load(config_path)

    app = FastAPI()
    app.include_router(router)
    app.state.settings = settings
    app.state.data_root = data_root
    app.state.config_path = config_path
    app.state.web_settings = types.SimpleNamespace(jwt_secret=JWT_SECRET)
    app.state.runner_deps = types.SimpleNamespace(
        llm=types.SimpleNamespace(default_model=settings.agent.default_model)
    )
    return {
        "client": TestClient(app),
        "app": app,
        "settings": settings,
        "config": config_path,
        "data_root": data_root,
        "token": create_jwt("admin", JWT_SECRET),
    }


def _auth(env: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {env['token']}"}


class TestAuth:
    def test_read_requires_token(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)

        assert env["client"].get("/api/settings/model").status_code == 401

    def test_save_requires_token(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)

        response = env["client"].post("/api/settings/model", json={"api_key": API_KEY})

        assert response.status_code == 401


class TestRead:
    def test_fresh_install_reports_the_default_provider_and_missing_key(
        self, tmp_path: Path
    ) -> None:
        env = _make_env(tmp_path)

        body = env["client"].get("/api/settings/model", headers=_auth(env)).json()

        assert body["provider"] == "deepseek"
        assert body["base_url"] == "https://api.deepseek.com"
        assert body["default_model"] == "deepseek-chat"
        assert body["models"] == ["deepseek-chat", "deepseek-reasoner"]
        assert body["api_key_set"] is False
        assert body["ready"] is False
        assert "设置 → 模型" in body["missing_reason"]

    def test_env_key_counts_as_configured(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-from-env")
        env = _make_env(tmp_path)

        body = env["client"].get("/api/settings/model", headers=_auth(env)).json()

        assert body["api_key_set"] is True
        assert body["ready"] is True
        assert body["missing_reason"] is None
        assert "sk-from-env" not in json.dumps(body)


class TestSave:
    def test_saving_a_key_makes_the_model_ready(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)

        response = env["client"].post(
            "/api/settings/model", json={"api_key": API_KEY}, headers=_auth(env)
        )

        assert response.status_code == 200
        body = response.json()
        assert body["api_key_set"] is True
        assert body["ready"] is True
        assert API_KEY not in response.text

    def test_key_goes_to_the_secrets_file_not_the_main_config(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)

        env["client"].post("/api/settings/model", json={"api_key": API_KEY}, headers=_auth(env))

        raw = env["config"].read_text(encoding="utf-8")
        assert API_KEY not in raw
        saved = json.loads(raw)
        reference = saved["agent"]["providers"]["deepseek"]["apiKey"]
        assert reference.startswith("{file:")
        secret_file = Path(reference[len("{file:") : -1])
        assert secret_file.read_text(encoding="utf-8").strip() == API_KEY
        assert stat.S_IMODE(secret_file.stat().st_mode) == 0o600

    def test_live_settings_and_llm_see_the_key_immediately(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)

        env["client"].post("/api/settings/model", json={"api_key": API_KEY}, headers=_auth(env))

        ps = env["settings"].agent.providers["deepseek"]
        assert ps.api_key == API_KEY
        assert env["app"].state.runner_deps.llm.default_model == "deepseek-chat"

    def test_saved_config_reloads_with_the_key_resolved(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)
        env["client"].post("/api/settings/model", json={"api_key": API_KEY}, headers=_auth(env))

        from opensteward.settings import load

        reloaded = load(env["config"])

        assert reloaded.agent.providers["deepseek"].api_key == API_KEY
        assert reloaded.agent.default_model == "deepseek-chat"

    def test_empty_key_means_leave_it_alone(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)
        env["client"].post("/api/settings/model", json={"api_key": API_KEY}, headers=_auth(env))

        response = env["client"].post(
            "/api/settings/model", json={"api_key": "  "}, headers=_auth(env)
        )

        assert response.status_code == 200
        assert response.json()["api_key_set"] is True
        assert env["settings"].agent.providers["deepseek"].api_key == API_KEY

    def test_base_url_and_models_can_be_changed_without_touching_the_key(
        self, tmp_path: Path
    ) -> None:
        env = _make_env(tmp_path)
        env["client"].post("/api/settings/model", json={"api_key": API_KEY}, headers=_auth(env))

        response = env["client"].post(
            "/api/settings/model",
            json={
                "base_url": "https://gateway.example/v1",
                "default_model": "gpt-4o",
                "models": ["gpt-4o", "gpt-4o-mini"],
            },
            headers=_auth(env),
        )

        assert response.status_code == 200
        body = response.json()
        assert body["base_url"] == "https://gateway.example/v1"
        assert body["default_model"] == "gpt-4o"
        assert body["models"] == ["gpt-4o", "gpt-4o-mini"]
        assert body["api_key_set"] is True

        saved = json.loads(env["config"].read_text(encoding="utf-8"))
        provider = saved["agent"]["providers"]["deepseek"]
        assert provider["baseURL"] == "https://gateway.example/v1"
        assert sorted(provider["models"]) == ["gpt-4o", "gpt-4o-mini"]
        assert saved["agent"]["default_model"] == "gpt-4o"

    def test_live_llm_default_model_is_updated(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)

        env["client"].post(
            "/api/settings/model",
            json={"default_model": "deepseek-reasoner"},
            headers=_auth(env),
        )

        assert env["settings"].agent.default_model == "deepseek-reasoner"
        assert env["app"].state.runner_deps.llm.default_model == "deepseek-reasoner"

    def test_default_model_must_be_one_of_the_declared_models(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)
        before = env["config"].read_text(encoding="utf-8")

        response = env["client"].post(
            "/api/settings/model",
            json={"default_model": "not-a-model"},
            headers=_auth(env),
        )

        assert response.status_code == 400
        assert env["config"].read_text(encoding="utf-8") == before

    def test_empty_models_list_is_rejected(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)

        response = env["client"].post(
            "/api/settings/model", json={"models": []}, headers=_auth(env)
        )

        assert response.status_code == 400

    def test_non_http_base_url_is_rejected(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path)
        before = env["config"].read_text(encoding="utf-8")

        response = env["client"].post(
            "/api/settings/model",
            json={"base_url": "ftp://gateway.example"},
            headers=_auth(env),
        )

        assert response.status_code == 400
        assert env["config"].read_text(encoding="utf-8") == before

    def test_other_config_keys_are_preserved(self, tmp_path: Path) -> None:
        env = _make_env(tmp_path, extra_config={"proactive_memory": {"enabled": False}})

        env["client"].post("/api/settings/model", json={"api_key": API_KEY}, headers=_auth(env))

        saved = json.loads(env["config"].read_text(encoding="utf-8"))
        assert saved["proactive_memory"] == {"enabled": False}

    def test_existing_models_keep_their_modalities(self, tmp_path: Path) -> None:
        env = _make_env(
            tmp_path,
            extra_config={
                "agent": {
                    "default_model": "vision-model",
                    "providers": {
                        "deepseek": {
                            "models": {
                                "vision-model": {
                                    "modalities": {"input": ["text", "image"], "output": ["text"]}
                                }
                            }
                        }
                    },
                }
            },
        )

        response = env["client"].post(
            "/api/settings/model",
            json={"models": ["vision-model", "deepseek-chat"], "default_model": "vision-model"},
            headers=_auth(env),
        )

        assert response.status_code == 200
        saved = json.loads(env["config"].read_text(encoding="utf-8"))
        entry = saved["agent"]["providers"]["deepseek"]["models"]["vision-model"]
        assert "image" in entry["modalities"]["input"]
