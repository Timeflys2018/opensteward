"""从 opencode.json 导入供应商：本机已有的配置不该手抄一遍。

设计 §13.2 的三条硬要求：启动时读、在内存里转换（密钥不落 ~/.opensteward）、
只接受 OpenAI 兼容供应商（其它报错而不是猜）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opensteward.config import ConfigError
from opensteward.settings import load

OPENCODE = {
    "provider": {
        "Mify-DeepSeek": {
            "npm": "@ai-sdk/openai-compatible",
            "options": {
                "baseURL": "http://gw.example/v1/",
                "apiKey": "sk-from-opencode",
            },
            "models": {"deepseek/deepseek-v4-pro": {"name": "DeepSeek V4 Pro"}},
        },
        "Anthropic": {
            "npm": "@ai-sdk/anthropic",
            "options": {"apiKey": "sk-anth"},
        },
    }
}


def _write(tmp_path: Path, product_cfg: dict) -> Path:
    cfg = tmp_path / "opensteward.json"
    cfg.write_text(json.dumps(product_cfg, ensure_ascii=False), encoding="utf-8")
    return cfg


def _opencode(tmp_path: Path, body: dict | None = None) -> Path:
    path = tmp_path / "opencode.json"
    path.write_text(json.dumps(body or OPENCODE, ensure_ascii=False), encoding="utf-8")
    return path


def _product(tmp_path: Path, *, providers: list[str], path: Path) -> dict:
    return {
        "channels": {"web": {"enabled": True}},
        "agent": {
            "default_model": "deepseek/deepseek-v4-pro",
            "providers_from_opencode": {"path": str(path), "providers": providers},
        },
    }


class TestImport:
    def test_imports_provider_from_opencode(self, tmp_path: Path) -> None:
        cfg = _write(
            tmp_path,
            _product(tmp_path, providers=["Mify-DeepSeek"], path=_opencode(tmp_path)),
        )

        settings = load(cfg)

        provider = settings.agent.providers["Mify-DeepSeek"]
        assert provider.base_url == "http://gw.example/v1/"
        assert provider.api_key == "sk-from-opencode"
        assert "deepseek/deepseek-v4-pro" in provider.models

    def test_absent_key_changes_nothing(self, tmp_path: Path) -> None:
        cfg = _write(
            tmp_path,
            {"channels": {"web": {"enabled": True}}, "agent": {"default_model": "gpt-4o"}},
        )

        settings = load(cfg)

        assert "Mify-DeepSeek" not in settings.agent.providers, "没配导入就不该凭空多出供应商"

    def test_missing_source_names_the_path(self, tmp_path: Path) -> None:
        cfg = _write(
            tmp_path,
            _product(
                tmp_path, providers=["Mify-DeepSeek"], path=tmp_path / "nope.json"
            ),
        )

        with pytest.raises(ConfigError) as exc:
            load(cfg)

        assert "nope.json" in str(exc.value)


class TestCompatibility:
    def test_incompatible_provider_is_refused(self, tmp_path: Path) -> None:
        cfg = _write(
            tmp_path,
            _product(tmp_path, providers=["Anthropic"], path=_opencode(tmp_path)),
        )

        with pytest.raises(ConfigError) as exc:
            load(cfg)

        message = str(exc.value)
        assert "Anthropic" in message
        assert "openai" in message.lower(), "报错要说清只支持 OpenAI 兼容供应商"

    def test_unknown_name_lists_importable(self, tmp_path: Path) -> None:
        cfg = _write(
            tmp_path,
            _product(tmp_path, providers=["Nope"], path=_opencode(tmp_path)),
        )

        with pytest.raises(ConfigError) as exc:
            load(cfg)

        assert "Mify-DeepSeek" in str(exc.value), "报错要列出可导入项"


class TestSecretHandling:
    def test_secret_is_not_written_back(self, tmp_path: Path) -> None:
        cfg = _write(
            tmp_path,
            _product(tmp_path, providers=["Mify-DeepSeek"], path=_opencode(tmp_path)),
        )

        load(cfg)

        assert "sk-from-opencode" not in cfg.read_text(encoding="utf-8"), (
            "密钥只留在内存里，不能写回产品配置"
        )
