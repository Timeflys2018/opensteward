"""组合根：注入的配置决定路由表，且只装载一次。

这一组断言的是"注入真的生效"，而不是"注入被接受"。因此每条都看实际产物：
路由表、app.state 上的对象身份、以及 load() 的失败行为。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opensteward.config import default_agent_settings
from opensteward.settings import SkillsExport
from zeyi.infra.settings import Settings

WEB_ROUTE_PREFIXES = ("/api", "/v1")


def _settings(**channels_web: object) -> Settings:
    payload: dict[str, object] = {}
    if channels_web:
        payload["channels"] = {"web": dict(channels_web)}
    settings = Settings.model_validate(payload)
    # 组合根要求至少一个供应商带密钥；不带密钥的 Settings 不是可启动配置。
    settings.agent = default_agent_settings(api_key="**-*-***-*-****-***")
    return settings


def _paths(app: object) -> set[str]:
    # FastAPI 0.165 把 include_router 的结果存成 _IncludedRouter 包装对象，
    # app.routes 里拿不到扁平路径；openapi() 的 paths 才是对外的真实路由表。
    return set(app.openapi()["paths"])  # type: ignore[attr-defined]


def _has_spa_mount(app: object) -> bool:
    return any(
        type(r).__name__ == "Mount" and getattr(r, "path", None) in ("", "/")
        for r in app.routes  # type: ignore[attr-defined]
    )


class TestInjectionDecidesRouteTable:
    def test_disabled_web_channel_registers_no_web_routes(self) -> None:
        from zeyi.app import AppExtensions, create_app

        app = create_app(AppExtensions(settings=_settings(enabled=False)))
        paths = _paths(app)

        offending = [p for p in paths if p.startswith(WEB_ROUTE_PREFIXES)]
        assert not offending, f"网页通道已关闭，却注册了 {offending}"
        assert not _has_spa_mount(app), "网页通道已关闭，却挂载了 SPA"

    def test_enabled_web_channel_registers_web_routes(self) -> None:
        from zeyi.app import AppExtensions, create_app

        app = create_app(AppExtensions(settings=_settings(enabled=True)))
        paths = _paths(app)

        assert "/api/sessions" in paths, f"网页通道已开启，路由表里却没有 /api/sessions: {sorted(paths)}"
        assert "/api/auth/token" in paths

    def test_injected_settings_object_is_the_one_stored(self) -> None:
        from zeyi.app import AppExtensions, create_app

        settings = _settings(enabled=False)
        app = create_app(AppExtensions(settings=settings))

        assert app.state.settings is settings, "app.state 上的不是注入的那个对象"

    def test_route_table_is_decided_by_injected_settings_not_disk(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from zeyi.app import AppExtensions, create_app

        monkeypatch.chdir(tmp_path)
        (tmp_path / "zeyi.json").write_text('{"channels": {"web": {"enabled": false}}}', encoding="utf-8")

        app = create_app(AppExtensions(settings=_settings(enabled=True)))

        assert "/api/sessions" in _paths(app), "工作目录里的配置文件不该影响注入的配置"


class TestZeroInjectionFallback:
    def test_create_app_without_extensions_still_builds(self) -> None:
        from zeyi.app import create_app

        app = create_app()
        assert "/health" in _paths(app)
        assert app.state.settings is not None


class TestLoad:
    def test_explicit_path_missing_fails_with_path(self, tmp_path: Path) -> None:
        from opensteward.settings import load

        missing = tmp_path / "nope.json"
        with pytest.raises(FileNotFoundError) as exc:
            load(missing)
        assert str(missing) in str(exc.value)

    def test_invalid_json_fails(self, tmp_path: Path) -> None:
        from opensteward.settings import load

        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        with pytest.raises(json.JSONDecodeError):
            load(bad)

    def test_explicit_path_does_not_write_example_config(self, tmp_path: Path) -> None:
        from opensteward.settings import load

        cfg = tmp_path / "cfg.json"
        cfg.write_text("{}", encoding="utf-8")
        before = set(tmp_path.iterdir())

        load(cfg)

        assert set(tmp_path.iterdir()) == before, "显式路径不应产生任何额外文件"

    def test_missing_default_config_is_created_then_loaded(self, tmp_path: Path) -> None:
        from opensteward.settings import load

        cfg = tmp_path / "opensteward.json"
        settings = load(config_path=None, default_config=cfg)

        assert cfg.is_file(), "首次启动应写出最小默认配置"
        assert isinstance(settings, Settings)

    def test_empty_env_var_is_treated_as_unset(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from opensteward.settings import load

        monkeypatch.setenv("OPENSTEWARD_CONFIG", "")
        cfg = tmp_path / "opensteward.json"

        load(config_path=None, default_config=cfg)

        assert cfg.is_file(), "空字符串应视同未设置，走默认路径而不是失败"

    def test_env_var_selects_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from opensteward.settings import load

        cfg = tmp_path / "from-env.json"
        cfg.write_text('{"server": {"port": 9123}}', encoding="utf-8")
        monkeypatch.setenv("OPENSTEWARD_CONFIG", str(cfg))

        settings = load(config_path=None, default_config=tmp_path / "unused.json")

        assert settings.server.port == 9123
        assert not (tmp_path / "unused.json").exists()


class TestServeLoadsOnce:
    def test_serve_loads_config_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import opensteward.app as product_app

        calls: list[int] = []
        settings = _settings(enabled=False)

        def fake_load(*args: object, **kwargs: object) -> tuple[Settings, SkillsExport]:
            calls.append(1)
            return settings, SkillsExport(dirs=[])

        monkeypatch.setattr(product_app, "load_with_skills", fake_load)
        monkeypatch.setattr(product_app.uvicorn, "run", lambda *a, **k: None)

        product_app.serve()

        assert len(calls) == 1, f"serve() 装载了 {len(calls)} 次配置，应为 1 次"

    def test_serve_passes_app_instance_not_factory_string(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import opensteward.app as product_app

        captured: dict[str, object] = {}

        def fake_run(target: object, **kwargs: object) -> None:
            captured["target"] = target
            captured.update(kwargs)

        monkeypatch.setattr(
            product_app, "load_with_skills", lambda *a, **k: (_settings(enabled=False), SkillsExport(dirs=[]))
        )
        monkeypatch.setattr(product_app.uvicorn, "run", fake_run)

        product_app.serve()

        assert not isinstance(captured["target"], str), "生产形态应传应用实例，不是导入字符串"
        assert captured.get("reload") is False

    def test_serve_never_triggers_engine_implicit_load(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import opensteward.app as product_app
        import zeyi.app as engine_app

        def boom(*args: object, **kwargs: object) -> Settings:
            raise AssertionError("serve() 触发了引擎的隐式配置装载")

        monkeypatch.setattr(engine_app, "load_settings", boom)
        monkeypatch.setattr(
            product_app, "load_with_skills", lambda *a, **k: (_settings(enabled=False), SkillsExport(dirs=[]))
        )
        monkeypatch.setattr(product_app.uvicorn, "run", lambda *a, **k: None)

        product_app.serve()

    def test_dev_uses_factory_string_with_reload(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import opensteward.app as product_app

        captured: dict[str, object] = {}

        def fake_run(target: object, **kwargs: object) -> None:
            captured["target"] = target
            captured.update(kwargs)

        monkeypatch.setattr(
            product_app, "load_with_skills", lambda *a, **k: (_settings(enabled=False), SkillsExport(dirs=[]))
        )
        monkeypatch.setattr(product_app.uvicorn, "run", fake_run)

        product_app.dev()

        assert captured["target"] == "opensteward.app:create_app"
        assert captured.get("factory") is True
        assert captured.get("reload") is True
