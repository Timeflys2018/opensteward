"""数据根：全部运行时路径由 `Settings.data_root` 派生。

背景：合并前引擎把 `~/.zeyi` 写死在四处字段默认值、两处硬编码与一个工厂兜底里，
并且无配置时会**写入** `~/.zeyi/configs/zeyi.example.json`。对 owner 的真实数据来说，
这是"启动一次就动了一次别人的东西"。
"""

from __future__ import annotations

from pathlib import Path

from zeyi.infra.settings import CONFIG_SEARCH_PATHS, Settings

LEGACY_HOME_KEY = ".zeyi"


def _settings_with_root(root: Path) -> Settings:
    return Settings.model_validate({"dataRoot": str(root)})


class TestDataRootDerivation:
    def test_default_data_root_is_the_product_own_directory(self) -> None:
        settings = Settings()
        root = Path(settings.data_root).expanduser()

        assert root.name == ".opensteward", f"默认数据根不是产品自己的目录：{root}"

    def test_memory_base_dir_follows_data_root(self) -> None:
        settings = _settings_with_root(Path("/tmp/om-root/memory-check"))
        assert str(settings.memory.base_dir).startswith("/tmp/om-root/memory-check")

    def test_workspaces_default_follows_data_root(self) -> None:
        settings = _settings_with_root(Path("/tmp/om-root/ws-check"))
        assert str(settings.workspaces.default).startswith("/tmp/om-root/ws-check")

    def test_managed_skills_dir_follows_data_root(self) -> None:
        settings = _settings_with_root(Path("/tmp/om-root/skills-check"))
        assert str(settings.skills.managed_skills_dir).startswith("/tmp/om-root/skills-check")

    def test_managed_subagents_dir_follows_data_root(self) -> None:
        settings = _settings_with_root(Path("/tmp/om-root/agents-check"))
        assert str(settings.subagent.managed_subagents_dir).startswith("/tmp/om-root/agents-check")

    def test_no_derived_path_still_points_at_the_legacy_home(self) -> None:
        settings = _settings_with_root(Path("/tmp/om-root/legacy-check"))
        paths = {
            "memory.base_dir": settings.memory.base_dir,
            "workspaces.default": settings.workspaces.default,
            "skills.managed_skills_dir": settings.skills.managed_skills_dir,
            "subagent.managed_subagents_dir": settings.subagent.managed_subagents_dir,
        }
        offenders = {name: p for name, p in paths.items() if LEGACY_HOME_KEY in str(p)}
        assert not offenders, f"这些路径仍指向宿主的旧目录：{offenders}"

    def test_explicit_subsystem_path_is_not_overwritten(self) -> None:
        settings = Settings.model_validate(
            {
                "dataRoot": "/tmp/om-root/explicit",
                "memory": {"baseDir": "/tmp/custom-memory"},
            }
        )
        assert settings.memory.base_dir == "/tmp/custom-memory"


class TestConfigSearchPaths:
    def test_engine_search_paths_do_not_include_the_legacy_home(self) -> None:
        offenders = [p for p in CONFIG_SEARCH_PATHS if LEGACY_HOME_KEY in p]
        assert not offenders, f"引擎搜索路径里还有宿主旧目录：{offenders}"

    def test_product_config_path_is_not_added_to_engine_search(self) -> None:
        offenders = [p for p in CONFIG_SEARCH_PATHS if "opensteward" in p]
        assert not offenders, (
            "产品配置路径不应进入引擎搜索：那会让引擎测试与 create_app() 读到真实用户配置"
        )


class TestExampleConfigWritesDataRoot:
    def test_example_lands_inside_an_existing_data_root(self, tmp_path: Path) -> None:
        from zeyi.infra import settings as settings_module

        root = tmp_path / "om"
        root.mkdir()
        settings = _settings_with_root(root)

        written = settings_module._ensure_example_config(settings)

        assert str(root) in str(written), f"示例配置写到了数据根之外：{written}"

    def test_missing_data_root_is_not_created_as_a_side_effect(self, tmp_path: Path) -> None:
        from zeyi.infra import settings as settings_module

        root = tmp_path / "not-yet"
        settings = _settings_with_root(root)

        settings_module._ensure_example_config(settings)

        assert not root.exists(), (
            "引擎的隐式装载路径把产品数据根创建出来了；数据根只该由产品启动时创建"
        )

    def test_example_never_touches_the_legacy_home(self, tmp_path: Path) -> None:
        from zeyi.infra import settings as settings_module

        root = tmp_path / "om2"
        root.mkdir()
        settings = _settings_with_root(root)

        written = settings_module._ensure_example_config(settings)

        assert LEGACY_HOME_KEY not in str(written)


class TestHardcodedPathFallbacks:
    def test_workspace_store_default_follows_settings(self, tmp_path: Path, monkeypatch) -> None:
        from zeyi.storage.workspace import file as file_module

        monkeypatch.setattr(
            file_module, "_default_workspace_base", lambda: tmp_path / "ws", raising=False
        )
        source = Path(file_module.__file__).read_text(encoding="utf-8")
        assert "Path.home() / \".zeyi/workspaces\"" not in source, (
            "FileWorkspaceStore 仍在硬编码宿主旧目录"
        )

    def test_session_store_fallback_follows_settings(self) -> None:
        source = Path("src/zeyi/storage/session/factory.py").read_text(encoding="utf-8")
        assert '"~/.zeyi/sessions"' not in source, "会话存储仍硬编码宿主旧目录"

    def test_agent_factory_fallback_follows_settings(self) -> None:
        source = Path("src/zeyi/core/agent/factory.py").read_text(encoding="utf-8")
        assert 'Path.home() / "zeyi-workspace"' not in source, "工厂兜底仍指向宿主目录"
