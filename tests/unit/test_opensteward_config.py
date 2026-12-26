"""模型配置：默认显式、导入用真解析、密钥只在内存。

三条硬要求：
1. JSONC 必须真解析——真实 opencode 配置里 9 个供应商的 baseURL 全含 `http://`，
   逐行正则去注释会把端点毁掉。
2. 默认模型必须**在某供应商的 models 里声明过**——只"可路由"会让未声明模型被前缀
   规则放行，直到首轮请求才在 API 侧失败。
3. 密钥绝不出现在日志、异常与落盘文件里。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from opensteward.config import (
    ConfigError,
    import_providers,
    mask_secret,
    parse_jsonc,
    resolve_secret,
    validate_default_model,
)
from opensteward.settings import SkillsExport
from zeyi.infra.settings import AgentSettings, ProviderSettings


class TestJsoncParsing:
    def test_line_comments_are_ignored(self) -> None:
        parsed = parse_jsonc('{\n  // 行注释\n  "a": 1\n}')
        assert parsed == {"a": 1}

    def test_block_comments_are_ignored(self) -> None:
        parsed = parse_jsonc('{\n  /* 块注释 */\n  "a": 1\n}')
        assert parsed == {"a": 1}

    def test_trailing_commas_are_tolerated(self) -> None:
        parsed = parse_jsonc('{"a": 1, "b": [1, 2,],}')
        assert parsed == {"a": 1, "b": [1, 2]}

    def test_urls_survive_comment_stripping(self) -> None:
        text = '{\n  // comment\n  "baseURL": "http://model.example.srv/v1"\n}'
        assert parse_jsonc(text)["baseURL"] == "http://model.example.srv/v1"

    def test_double_slash_inside_a_string_is_not_a_comment(self) -> None:
        parsed = parse_jsonc('{"url": "https://a.example/*not-a-comment*/x"}')
        assert parsed["url"] == "https://a.example/*not-a-comment*/x"

    def test_real_shaped_provider_block_parses(self, tmp_path: Path) -> None:
        cfg = tmp_path / "opencode.json"
        cfg.write_text(
            """{
  // 供应商
  "provider": {
    "Mify-DeepSeek": {
      "npm": "@ai-sdk/openai-compatible",
      "options": { "baseURL": "http://gateway.example.com/v1/", "apiKey": "sk-x" },
      "models": { "deepseek/deepseek-v4-pro": {} },
    },
  },
}""",
            encoding="utf-8",
        )
        parsed = parse_jsonc(cfg.read_text(encoding="utf-8"))
        assert "Mify-DeepSeek" in parsed["provider"]
        assert parsed["provider"]["Mify-DeepSeek"]["options"]["baseURL"].endswith("/v1/")


class TestSecretForms:
    def test_plaintext_is_returned_as_is(self) -> None:
        assert resolve_secret("sk-plain") == "sk-plain"

    def test_env_form_reads_the_variable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MY_KEY", "sk-from-env")
        assert resolve_secret("{env:MY_KEY}") == "sk-from-env"

    def test_env_form_strips_surrounding_whitespace(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MY_KEY", "  sk-padded \n")
        assert resolve_secret("{env:MY_KEY}") == "sk-padded"

    def test_env_form_names_the_missing_variable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ABSENT_KEY", raising=False)
        with pytest.raises(ConfigError) as exc:
            resolve_secret("{env:ABSENT_KEY}")
        assert "ABSENT_KEY" in str(exc.value)

    def test_env_form_blank_is_treated_as_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("BLANK_KEY", "   ")
        with pytest.raises(ConfigError) as exc:
            resolve_secret("{env:BLANK_KEY}")
        assert "BLANK_KEY" in str(exc.value)

    def test_file_form_reads_the_file(self, tmp_path: Path) -> None:
        keyfile = tmp_path / "key.txt"
        keyfile.write_text("sk-from-file\n", encoding="utf-8")
        assert resolve_secret(f"{{file:{keyfile}}}") == "sk-from-file"

    def test_file_form_strips_leading_bom_and_space(self, tmp_path: Path) -> None:
        keyfile = tmp_path / "bom.txt"
        keyfile.write_bytes(b"\xef\xbb\xbf  sk-bom\r\n")
        assert resolve_secret(f"{{file:{keyfile}}}") == "sk-bom"

    def test_file_form_names_the_unreadable_path(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError) as exc:
            resolve_secret(f"{{file:{tmp_path / 'nope.txt'}}}")
        assert "nope.txt" in str(exc.value)

    def test_file_form_empty_after_stripping_fails(self, tmp_path: Path) -> None:
        keyfile = tmp_path / "blank.txt"
        keyfile.write_text("  \n\r\n", encoding="utf-8")
        with pytest.raises(ConfigError):
            resolve_secret(f"{{file:{keyfile}}}")


def _write_opencode(tmp_path: Path, providers: dict) -> Path:
    cfg = tmp_path / "opencode.json"
    cfg.write_text(json.dumps({"provider": providers}), encoding="utf-8")
    return cfg


def _compatible(**overrides) -> dict:
    body = {
        "npm": "@ai-sdk/openai-compatible",
        "options": {"baseURL": "http://gw.example/v1", "apiKey": "sk-abc"},
        "models": {"vendor/model-a": {}},
    }
    body.update(overrides)
    return body


class TestImportProviders:
    def test_imports_a_compatible_provider(self, tmp_path: Path) -> None:
        cfg = _write_opencode(tmp_path, {"Mine": _compatible()})

        imported = import_providers(cfg, ["Mine"], builtin_names={"deepseek"})

        assert "Mine" in imported
        provider = imported["Mine"]
        assert provider.base_url == "http://gw.example/v1"
        assert provider.api_key == "sk-abc"
        assert "vendor/model-a" in provider.models
        assert provider.litellm_provider == "openai"

    def test_namespaced_model_id_is_preserved(self, tmp_path: Path) -> None:
        cfg = _write_opencode(tmp_path, {"Mine": _compatible()})

        imported = import_providers(cfg, ["Mine"], builtin_names=set())

        assert "vendor/model-a" in imported["Mine"].models

    def test_non_openai_compatible_is_rejected_with_importable_list(
        self, tmp_path: Path
    ) -> None:
        cfg = _write_opencode(
            tmp_path,
            {
                "Google": {"npm": "@ai-sdk/google", "models": {"g": {}}},
                "Mine": _compatible(),
            },
        )

        with pytest.raises(ConfigError) as exc:
            import_providers(cfg, ["Google"], builtin_names=set())
        message = str(exc.value)
        assert "Google" in message
        assert "Mine" in message, "错误里没有列出自定义可导入项"

    def test_missing_provider_name_is_rejected(self, tmp_path: Path) -> None:
        cfg = _write_opencode(tmp_path, {"Mine": _compatible()})

        with pytest.raises(ConfigError) as exc:
            import_providers(cfg, ["Ghost"], builtin_names=set())
        assert "Ghost" in str(exc.value)

    def test_import_name_colliding_with_builtin_is_rejected(self, tmp_path: Path) -> None:
        cfg = _write_opencode(tmp_path, {"deepseek": _compatible()})

        with pytest.raises(ConfigError) as exc:
            import_providers(cfg, ["deepseek"], builtin_names={"deepseek"})
        assert "deepseek" in str(exc.value)

    def test_default_model_declared_twice_takes_the_first_and_warns_once(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        cfg = _write_opencode(
            tmp_path,
            {
                "First": _compatible(),
                "Second": _compatible(),
            },
        )

        with caplog.at_level(logging.WARNING):
            imported = import_providers(cfg, ["First", "Second"], builtin_names=set())

        assert list(imported) == ["First", "Second"]
        notices = [r for r in caplog.records if "vendor/model-a" in r.message]
        assert len(notices) == 1, "同一模型多处声明应只说明一次"


class TestDefaultModelValidation:
    def test_declared_default_model_passes(self) -> None:
        settings = AgentSettings(
            default_model="vendor/model-a",
            providers={"Mine": ProviderSettings(models={"vendor/model-a": {}})},
        )
        validate_default_model(settings)  # 不抛即通过

    def test_undeclared_default_model_fails_with_available_list(self) -> None:
        settings = AgentSettings(
            default_model="vendor/other",
            providers={"Mine": ProviderSettings(models={"vendor/model-a": {}})},
        )
        with pytest.raises(ConfigError) as exc:
            validate_default_model(settings)
        message = str(exc.value)
        assert "vendor/other" in message
        assert "vendor/model-a" in message

    def test_prefix_routable_but_undeclared_still_fails(self) -> None:
        settings = AgentSettings(
            default_model="vendor/ghost",
            providers={
                "Mine": ProviderSettings(models={"vendor/model-a": {}}, prefixes=["vendor"])
            },
        )
        with pytest.raises(ConfigError):
            validate_default_model(settings)


class TestSecretNeverLeaks:
    def test_mask_keeps_only_a_short_hint(self) -> None:
        masked = mask_secret("sk-1234567890abcdef")
        assert "1234567890abcdef" not in masked
        assert masked.startswith("sk-")

    def test_mask_of_empty_is_empty(self) -> None:
        assert mask_secret("") == ""

    def test_import_error_does_not_contain_the_key(self, tmp_path: Path) -> None:
        cfg = _write_opencode(
            tmp_path,
            {"Mine": _compatible(npm="@ai-sdk/google", options={"apiKey": "sk-SECRET-xyz"})},
        )
        with pytest.raises(ConfigError) as exc:
            import_providers(cfg, ["Mine"], builtin_names=set())
        assert "sk-SECRET-xyz" not in str(exc.value)

    def test_import_does_not_log_the_key(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        cfg = _write_opencode(
            tmp_path, {"Mine": _compatible(options={"apiKey": "sk-SECRET-xyz"})}
        )
        with caplog.at_level(logging.DEBUG):
            import_providers(cfg, ["Mine"], builtin_names=set())
        assert "sk-SECRET-xyz" not in caplog.text

    def test_masked_key_is_what_gets_printed(self, tmp_path: Path) -> None:
        cfg = _write_opencode(
            tmp_path, {"Mine": _compatible(options={"apiKey": "sk-SECRET-xyz"})}
        )
        imported = import_providers(cfg, ["Mine"], builtin_names=set())
        shown = mask_secret(imported["Mine"].api_key or "")
        assert "sk-SECRET-xyz" not in shown


class TestDefaultProvider:
    def test_default_is_deepseek_with_explicit_default_model(self) -> None:
        from opensteward.config import default_agent_settings

        agent = default_agent_settings()

        assert agent.default_provider == "deepseek"
        assert agent.default_model in agent.providers["deepseek"].models
        assert agent.providers["deepseek"].base_url.startswith("https://api.deepseek.com")

    def test_deepseek_key_comes_from_a_named_env_var(self) -> None:
        from opensteward.config import deepseek_key_env_var

        assert deepseek_key_env_var() == "DEEPSEEK_API_KEY"

    def test_missing_default_key_names_the_variable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from opensteward.config import require_default_key

        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        with pytest.raises(ConfigError) as exc:
            require_default_key()
        assert "DEEPSEEK_API_KEY" in str(exc.value)

    def test_default_model_declares_modalities(self) -> None:
        from opensteward.config import default_agent_settings

        agent = default_agent_settings()
        entry = agent.providers["deepseek"].models[agent.default_model]
        assert entry.modalities.input


def _minimal(tmp_path: Path) -> Path:
    cfg = tmp_path / "opensteward.json"
    cfg.write_text("{}", encoding="utf-8")
    return cfg


def _provider_config(
    tmp_path: Path,
    api_key: str,
    *,
    model: str = "gateway-model",
    base_url: str = "https://gateway.example/v1",
) -> Path:
    cfg = tmp_path / "opensteward.json"
    cfg.write_text(
        json.dumps(
            {
                "agent": {
                    "default_model": model,
                    "default_provider": "gateway",
                    "providers": {
                        "gateway": {
                            "apiKey": api_key,
                            "baseURL": base_url,
                            "litellmProvider": "openai",
                            "models": {model: {}},
                        }
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    return cfg


class TestEnvKeyReachesTheProvider:
    """规格：「只设密钥即可使用」——设了环境变量并重启，首轮对话即可用。

    这条曾经是断的：``default_agent_settings()`` 不带密钥构造，环境变量根本没接进
    ``ProviderSettings.api_key``，于是 litellm 在无密钥下调 ``OPENAI_API_KEY``，
    报出的变量名与实际该设的那个不一致。
    """

    def test_env_key_lands_in_the_default_provider(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.settings import load

        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-env-wired")
        agent = load(_minimal(tmp_path)).agent

        assert agent.providers["deepseek"].api_key == "sk-env-wired"

    def test_env_key_is_stripped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.settings import load

        monkeypatch.setenv("DEEPSEEK_API_KEY", "  sk-padded \n")
        agent = load(_minimal(tmp_path)).agent

        assert agent.providers["deepseek"].api_key == "sk-padded"

    def test_blank_env_key_does_not_become_a_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.settings import load

        monkeypatch.setenv("DEEPSEEK_API_KEY", "   ")
        agent = load(_minimal(tmp_path)).agent

        assert not agent.providers["deepseek"].api_key

    def test_explicitly_configured_provider_is_not_overwritten(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.settings import load

        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-env-wired")
        cfg = tmp_path / "opensteward.json"
        cfg.write_text(
            json.dumps(
                {
                    "agent": {
                        "default_model": "deepseek-chat",
                        "default_provider": "deepseek",
                        "providers": {
                            "deepseek": {
                                "apiKey": "sk-from-config",
                                "models": {"deepseek-chat": {}},
                            }
                        },
                    }
                }
            ),
            encoding="utf-8",
        )

        agent = load(cfg).agent

        assert agent.providers["deepseek"].api_key == "sk-from-config"


class TestConfigFileKeyForms:
    """配置文件里的 apiKey 也接受 ``{env:}`` / ``{file:}``。

    规格写着「密钥只以环境变量名声明」。若只有导入路径支持这种写法，用户想用自己的
    端点就只能把明文密钥写进数据根，正好违反旁边那条「密钥不落盘」。
    """

    def test_env_form_in_config_is_resolved(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.settings import load

        monkeypatch.setenv("SOME_GATEWAY_KEY", "sk-from-env")
        agent = load(_provider_config(tmp_path, "{env:SOME_GATEWAY_KEY}")).agent

        assert agent.providers["gateway"].api_key == "sk-from-env"

    def test_missing_env_names_the_variable_in_a_warning_and_loads_without_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """解不开的引用按未配置处理：服务要起得来，告警里点名是哪个变量。"""
        from opensteward.config import missing_model_key
        from opensteward.settings import load

        monkeypatch.delenv("ABSENT_KEY_VAR", raising=False)
        with caplog.at_level(logging.WARNING):
            settings = load(_provider_config(tmp_path, "{env:ABSENT_KEY_VAR}"))

        assert settings.agent.providers["gateway"].api_key is None
        assert "ABSENT_KEY_VAR" in caplog.text
        message = missing_model_key(settings)
        assert message is not None and "gateway" in message

    def test_file_form_in_config_is_resolved(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.settings import load

        key_file = tmp_path / "key.txt"
        key_file.write_text("\ufeff  sk-from-file  \n", encoding="utf-8")
        agent = load(_provider_config(tmp_path, f"{{file:{key_file}}}")).agent

        assert agent.providers["gateway"].api_key == "sk-from-file"

    def test_plaintext_key_stays_plaintext(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.settings import load

        agent = load(_provider_config(tmp_path, "sk-plain")).agent

        assert agent.providers["gateway"].api_key == "sk-plain"


class TestMissingKeyIsActionable:
    """规格：缺少密钥时 MUST 指出具体要设的环境变量名，MUST NOT 只报"认证失败"。"""

    def test_no_key_anywhere_names_the_environment_variable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.config import missing_model_key
        from opensteward.settings import load

        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        settings = load(_minimal(tmp_path))

        message = missing_model_key(settings)

        assert message is not None
        assert "DEEPSEEK_API_KEY" in message

    def test_a_keyed_provider_is_ready(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.config import missing_model_key
        from opensteward.settings import load

        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-env-wired")

        assert missing_model_key(load(_minimal(tmp_path))) is None

    def test_other_provider_with_a_key_does_not_mask_the_default_model_provider(
        self, tmp_path: Path
    ) -> None:
        """默认模型那家没 key、另一家有 key：不能报"已就绪"（一说话仍然认证失败）。"""
        from opensteward.config import missing_model_key
        from zeyi.infra.settings import Settings

        settings = Settings.model_validate(
            {
                "agent": {
                    "default_provider": "deepseek",
                    "default_model": "deepseek-chat",
                    "providers": {
                        "deepseek": {"models": {"deepseek-chat": {}}},
                        "other": {"apiKey": "sk-other", "models": {"m": {}}},
                    },
                }
            }
        )

        message = missing_model_key(settings)

        assert message is not None
        assert "deepseek" in message

    def test_local_keyless_provider_is_ready(self, tmp_path: Path) -> None:
        from opensteward.config import missing_model_key
        from zeyi.infra.settings import Settings

        settings = Settings.model_validate(
            {
                "agent": {
                    "default_provider": "ollama",
                    "default_model": "llama3",
                    "providers": {
                        "ollama": {
                            "baseURL": "http://127.0.0.1:11434",
                            "litellmProvider": "ollama",
                            "models": {"llama3": {}},
                        }
                    },
                }
            }
        )

        assert missing_model_key(settings) is None

    def test_loading_without_a_key_still_succeeds(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """装载本身保持宽松：没密钥也要能读配置（测试与只读命令依赖这一点）。"""
        from opensteward.settings import load

        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        settings = load(_minimal(tmp_path))

        assert settings.agent.default_model == "deepseek-chat"


class TestStartupWithoutAKey:
    """没配密钥也能起服务：用户要靠这个界面进「设置 → 模型」填自己的 key。

    旧行为是启动时硬失败——那等于把"首次配置"唯一入口关在门外。
    """

    def test_serve_reaches_uvicorn_without_a_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import opensteward.app as app_module
        from opensteward.settings import load as real_load

        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        settings = real_load(_minimal(tmp_path))
        started: list[object] = []
        monkeypatch.setattr(
            app_module, "load_with_skills", lambda: (settings, SkillsExport(dirs=[]))
        )
        monkeypatch.setattr(app_module.uvicorn, "run", lambda *a, **k: started.append(a))

        app_module.serve()

        assert started, "没有密钥时也应启动服务，界面才能引导用户填写密钥"

    def test_serve_reaches_uvicorn_with_a_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import opensteward.app as app_module
        from opensteward.settings import load as real_load

        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-env-wired")
        settings = real_load(_minimal(tmp_path))
        started: list[object] = []
        monkeypatch.setattr(
            app_module, "load_with_skills", lambda: (settings, SkillsExport(dirs=[]))
        )
        monkeypatch.setattr(app_module.uvicorn, "run", lambda *a, **k: started.append(a))

        app_module.serve()

        assert started, "有密钥时应当启动"
