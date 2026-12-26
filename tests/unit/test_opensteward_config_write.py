"""配置写回：不许丢键、不许写坏、密钥不许进主配置。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opensteward.config_write import (
    ConfigWriteError,
    merged,
    read_raw,
    secret_is_set,
    secret_path,
    write_patch,
    write_secret,
)
from opensteward.settings import load_with_skills, validate_engine


@pytest.fixture()
def config_file(tmp_path: Path) -> Path:
    path = tmp_path / "opensteward.json"
    path.write_text(
        json.dumps(
            {
                "agent": {"name": "custom", "max_steps": 7},
                "skills_dirs": ["/tmp/skills"],
                "browser": {"executable": "/usr/bin/chrome"},
                "proactive_memory": {"enabled": False},
                "channels": {
                    "feishu": {
                        "appId": "cli_old",
                        "enabled": False,
                        "sessionScope": "chat",
                        "groupContextSize": 33,
                    }
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


class TestPreserveUnknownKeys:
    def test_write_keeps_unrelated_keys(self, config_file: Path) -> None:
        write_patch(config_file, {"channels.feishu.appSecret": "s3cret"})

        body = json.loads(config_file.read_text(encoding="utf-8"))

        assert body["channels"]["feishu"]["appId"] == "cli_old"
        assert body["channels"]["feishu"]["appSecret"] == "s3cret"
        assert body["agent"] == {"name": "custom", "max_steps": 7}
        assert body["skills_dirs"] == ["/tmp/skills"]
        assert body["browser"] == {"executable": "/usr/bin/chrome"}
        assert body["proactive_memory"] == {"enabled": False}
        assert body["channels"]["feishu"]["sessionScope"] == "chat"
        assert body["channels"]["feishu"]["groupContextSize"] == 33

    def test_merge_creates_missing_intermediate_mappings(self) -> None:
        body = merged({}, {"channels.feishu.appId": "x"})

        assert body == {"channels": {"feishu": {"appId": "x"}}}

    def test_merge_replaces_scalar_where_mapping_expected(self) -> None:
        """手写的 `"feishu": "broken"` 不该让保存崩掉；以补丁为准。"""
        body = merged({"channels": {"feishu": "broken"}}, {"channels.feishu.appId": "x"})

        assert body == {"channels": {"feishu": {"appId": "x"}}}


class TestValidation:
    def test_invalid_patch_is_rejected_and_disk_unchanged(self, config_file: Path) -> None:
        before = config_file.read_text(encoding="utf-8")

        with pytest.raises(ConfigWriteError):
            write_patch(config_file, {"nonexistent_top_level": True})

        assert config_file.read_text(encoding="utf-8") == before

    def test_already_broken_file_is_not_written_into(self, tmp_path: Path) -> None:
        """文件里已有引擎不认识的键 = 这份配置本来就起不来；
        此时拒绝保存并说明原因，比写进去留一个下次启动才炸的坑更诚实。"""
        path = tmp_path / "broken.json"
        path.write_text(json.dumps({"legacy_unknown_key": 1}), encoding="utf-8")

        with pytest.raises(ConfigWriteError):
            write_patch(path, {"channels.feishu.appId": "x"})
        assert json.loads(path.read_text(encoding="utf-8")) == {"legacy_unknown_key": 1}

    def test_wrong_type_is_rejected(self, config_file: Path) -> None:
        with pytest.raises(ConfigWriteError):
            write_patch(config_file, {"channels.feishu.enabled": {"not": "a bool"}})

    def test_validate_engine_matches_startup_loader(self, tmp_path: Path) -> None:
        """校验器与启动装载必须同判：两边漂移会让写前校验变成安慰剂。"""
        good = {"channels": {"feishu": {"appId": "a", "appSecret": "b", "enabled": True}}}
        assert validate_engine(good).channels.feishu.enabled is True
        loaded, _ = load_with_skills(_dump(tmp_path / "good", good))
        assert loaded.channels.feishu.enabled is True

        bad = {"definitely_not_a_settings_key": 1}
        with pytest.raises(Exception):
            validate_engine(bad)
        with pytest.raises(Exception):
            load_with_skills(_dump(tmp_path / "bad", bad))


def _dump(directory: Path, payload: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "opensteward.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


class TestSecrets:
    def test_secret_written_outside_main_config(self, config_file: Path, tmp_path: Path) -> None:
        ref = write_secret(tmp_path, "feishu-app-secret", "  topsecret  ")

        stored = secret_path(tmp_path, "feishu-app-secret")
        assert stored.read_text(encoding="utf-8") == "topsecret\n"
        assert ref == f"{{file:{stored}}}"
        assert "topsecret" not in config_file.read_text(encoding="utf-8")

    def test_secret_file_permissions_are_0600(self, tmp_path: Path) -> None:
        write_secret(tmp_path, "a", "v")

        assert secret_path(tmp_path, "a").stat().st_mode & 0o777 == 0o600

    def test_empty_secret_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigWriteError):
            write_secret(tmp_path, "a", "   ")

    def test_secret_is_set_resolves_reference(self, tmp_path: Path) -> None:
        ref = write_secret(tmp_path, "a", "v")

        assert secret_is_set(ref) is True

    def test_reference_to_missing_file_is_not_set(self, tmp_path: Path) -> None:
        """引用串本身非空，但目标文件不存在——这就是"没配"，不能判成已设置。"""
        assert secret_is_set(f"{{file:{tmp_path / 'nope'}}}") is False

    def test_reference_to_empty_file_is_not_set(self, tmp_path: Path) -> None:
        target = tmp_path / "empty"
        target.write_text("   \n", encoding="utf-8")

        assert secret_is_set(f"{{file:{target}}}") is False

    def test_plain_value_counts_as_set(self) -> None:
        assert secret_is_set("plainvalue") is True
        assert secret_is_set("") is False
        assert secret_is_set(None) is False


class TestReadRaw:
    def test_missing_file_reads_as_empty(self, tmp_path: Path) -> None:
        assert read_raw(tmp_path / "absent.json") == {}

    def test_jsonc_comments_are_tolerated(self, tmp_path: Path) -> None:
        path = tmp_path / "c.json"
        path.write_text('{\n  // 注释\n  "a": 1,\n}\n', encoding="utf-8")

        assert read_raw(path) == {"a": 1}


class TestSecretNameSafety:
    """密钥名由 `连接器 id + 配置路径末段` 拼出，两者都可能来自用户目录的 yaml。

    不拦就是"用一份 connector.yaml 往数据根外写文件"。
    """

    @pytest.mark.parametrize(
        "name",
        ["../../evil", "a/b", "a\\b", ".hidden", "", "..", "feishu/../x"],
    )
    def test_traversal_names_are_rejected(self, tmp_path: Path, name: str) -> None:
        with pytest.raises(ConfigWriteError):
            write_secret(tmp_path, name, "v")

    def test_nothing_written_outside_data_root(self, tmp_path: Path) -> None:
        root = tmp_path / "data"
        root.mkdir()
        with pytest.raises(ConfigWriteError):
            write_secret(root, "../../evil", "v")

        assert not (tmp_path / "evil").exists()
        assert not (root.parent / "evil").exists()


class TestProviderImportDrift:
    """`providers_from_opencode` 只剥掉不执行，校验就成了安慰剂。

    用户配置里写着指向一个不存在的 opencode.json，改飞书配置也能保存成功，
    下次启动却直接起不来——这类"保存时不说、启动时炸"的坑必须在校验阶段拦住。
    """

    def test_missing_import_source_is_rejected_at_write(self, config_file: Path) -> None:
        with pytest.raises(ConfigWriteError):
            write_patch(
                config_file,
                {
                    "agent.providers_from_opencode": {
                        "path": "/nonexistent/opencode.json",
                        "providers": ["openai"],
                    }
                },
            )

        body = json.loads(config_file.read_text(encoding="utf-8"))
        assert "providers_from_opencode" not in body.get("agent", {})

    def test_empty_provider_list_is_rejected(self, config_file: Path, tmp_path: Path) -> None:
        source = tmp_path / "opencode.json"
        source.write_text(json.dumps({"provider": {}}), encoding="utf-8")

        with pytest.raises(ConfigWriteError):
            write_patch(
                config_file,
                {"agent.providers_from_opencode": {"path": str(source), "providers": []}},
            )

    def test_validate_engine_and_loader_agree_on_bad_import(self, tmp_path: Path) -> None:
        bad = {
            "agent": {
                "providers_from_opencode": {
                    "path": "/nonexistent/opencode.json",
                    "providers": ["openai"],
                }
            }
        }

        with pytest.raises(Exception):
            validate_engine(bad)
        with pytest.raises(Exception):
            load_with_skills(_dump(tmp_path / "badimport", bad))


class TestValidateEnginePurity:
    def test_validate_engine_does_not_mutate_input(self, tmp_path: Path) -> None:
        """校验函数改调用方的 dict，会让"先校验再写"变成"校验时就丢了配置"。"""
        source = tmp_path / "opencode.json"
        source.write_text(json.dumps({"provider": {}}), encoding="utf-8")
        payload = {
            "agent": {"providers_from_opencode": {"path": str(source), "providers": []}}
        }
        before = json.loads(json.dumps(payload))

        with pytest.raises(Exception):
            validate_engine(payload)

        assert payload == before, "校验把输入改掉了"


class TestChannelOnlyLoad:
    """`opensteward feishu probe|send|read` 与模型无关，不该被模型密钥卡死。

    真机踩到：没 export MIFY_GATEWAY_KEY 的 shell 里跑 `feishu probe`，
    报的是"无法取得模型密钥"——一个不需要模型的命令被模型密钥拦下。
    """

    def test_load_channels_ignores_missing_model_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from opensteward.settings import load_channels

        monkeypatch.delenv("MIFY_GATEWAY_KEY", raising=False)
        path = _dump(
            tmp_path / "chan",
            {"channels": {"feishu": {"appId": "cli_x", "appSecret": "shh"}}},
        )

        settings = load_channels(path)

        assert settings.channels.feishu.app_id == "cli_x"

    def test_load_starts_even_when_provider_key_is_unresolvable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """`{env:VAR}` 没设时装载不许抛：抛了用户就进不去填密钥的界面。

        真机踩到：配置里写着 `{env:MIFY_GATEWAY_KEY}`，在没 export 的 shell 里
        `scripts/desktop.sh` 直接起不来，界面都打不开，也就无从把密钥填进去。
        """
        from opensteward.config import missing_model_key
        from opensteward.settings import load_channels

        monkeypatch.delenv("MIFY_GATEWAY_KEY", raising=False)
        path = _dump(
            tmp_path / "chan2",
            {
                "agent": {
                    "default_provider": "mify",
                    "default_model": "deepseek/deepseek-v4-pro",
                    "providers": {
                        "mify": {
                            "api_key": "{env:MIFY_GATEWAY_KEY}",
                            "base_url": "http://x/v1",
                            "models": {"deepseek/deepseek-v4-pro": {}},
                        }
                    },
                },
                "channels": {"feishu": {"appId": "cli_x", "appSecret": "s"}},
            },
        )

        loaded, _sk = load_with_skills(path)

        assert loaded.agent.providers["mify"].api_key is None
        message = missing_model_key(loaded)
        assert message is not None and "mify" in message
        assert "MIFY_GATEWAY_KEY" in caplog.text
        assert load_channels(path).channels.feishu.app_id == "cli_x"


class TestChannelSecretsResolved:
    """`{file:}` 引用只被"可用性判定"解析、没被装载解析，是本 change 最坏的假绿：

    界面与 `connector_search` 说可用（那一层解析了），引擎与 `opensteward feishu` 拿到的
    却是字面引用串，第一次换令牌就失败。
    """

    def test_file_reference_becomes_real_secret(self, tmp_path: Path) -> None:
        from opensteward.settings import load_channels

        target = tmp_path / "s"
        target.write_text("REAL-APP-SECRET\n", encoding="utf-8")
        path = _dump(
            tmp_path / "chan",
            {"channels": {"feishu": {"appId": "cli_x", "appSecret": f"{{file:{target}}}"}}},
        )

        loaded, _sk = load_with_skills(path)
        assert loaded.channels.feishu.app_secret == "REAL-APP-SECRET"
        assert load_channels(path).channels.feishu.app_secret == "REAL-APP-SECRET"

    def test_unresolvable_reference_empties_instead_of_raising(self, tmp_path: Path) -> None:
        """解析失败必须置空而不是抛：抛就是 E14 那个"填错凭据连设置界面都打不开"复活。"""
        from opensteward.settings import load_channels

        path = _dump(
            tmp_path / "chan2",
            {
                "channels": {
                    "feishu": {
                        "appId": "cli_x",
                        "appSecret": "{file:/nonexistent/secret}",
                    }
                }
            },
        )

        loaded, _sk = load_with_skills(path)
        assert loaded.channels.feishu.app_secret == ""
        assert load_channels(path).channels.feishu.app_secret == ""


class TestSecretNameBraces:
    def test_braces_are_rejected(self, tmp_path: Path) -> None:
        """名字里带 `}` 会让 `{file:...}` 匹配不上，引用解析退化成返回字面串。"""
        for name in ("feishu}-appSecret", "feishu-{appSecret", "a{b}c"):
            with pytest.raises(ConfigWriteError):
                write_secret(tmp_path, name, "v")


class TestValidateMatchesLoaderOnProviderKeys:
    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param(
                {
                    "agent": {
                        "default_provider": "mify",
                        "default_model": "not/declared-model",
                        "providers": {
                            "mify": {
                                "api_key": "sk-x",
                                "base_url": "http://x/v1",
                                "models": {"deepseek/deepseek-v4-pro": {}},
                            }
                        },
                    }
                },
                id="undeclared-default-model",
            ),
        ],
    )
    def test_validate_engine_rejects_what_loader_rejects(
        self, tmp_path: Path, payload: dict, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENSTEWARD_TEST_UNSET_KEY", raising=False)

        with pytest.raises(Exception):
            validate_engine(payload)
        with pytest.raises(Exception):
            load_with_skills(_dump(tmp_path / "bad", payload))

    @pytest.mark.parametrize(
        "api_key",
        ["{env:OPENSTEWARD_TEST_UNSET_KEY}", "{file:/nonexistent/key}"],
        ids=["unset-env", "missing-file"],
    )
    def test_unresolvable_key_is_accepted_by_both(
        self, tmp_path: Path, api_key: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """两边都按"未配置"处理：说不可用由界面/对话报，不在装载时把人挡在外面。"""
        monkeypatch.delenv("OPENSTEWARD_TEST_UNSET_KEY", raising=False)
        payload = {
            "agent": {
                "default_provider": "mify",
                "default_model": "deepseek/deepseek-v4-pro",
                "providers": {
                    "mify": {
                        "api_key": api_key,
                        "base_url": "http://x/v1",
                        "models": {"deepseek/deepseek-v4-pro": {}},
                    }
                },
            }
        }

        validated = validate_engine(payload)
        loaded, _sk = load_with_skills(_dump(tmp_path / "ok", payload))

        assert validated.agent.providers["mify"].api_key is None
        assert loaded.agent.providers["mify"].api_key is None
