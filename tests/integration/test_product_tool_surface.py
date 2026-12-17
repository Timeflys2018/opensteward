"""产品工具面：注册与"技能分级看到的工具集"必须一致。

这里的核心是一个顺序陷阱：提供者在**注册完成之前**绑定注册表的话，此刻表里还没有
`connector_search` / `skill_search`，而 67/67 个外部技能的主流程都会命中"无"，索引
会直接空掉。所以本文件断言的不是"注册成功"，而是"绑定时两个新工具已经在表里"。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from opensteward.app import SkillRuntime, build_extensions
from opensteward.config import default_agent_settings
from zeyi.infra.settings import Settings

# 记忆工具只在 deps.memory_store 存在时注册（P0 已有覆盖），这里只锁本 change 新增的两个。
PRODUCT_TOOLS = ("connector_search", "skill_search")


class _Tools:
    """最小注册表替身：只实现注册入口用到的三个方法。"""

    def __init__(self) -> None:
        self._tools: dict[str, Any] = {}

    def register(self, tool: Any) -> None:
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool: {tool.name}")
        self._tools[tool.name] = tool

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def names(self) -> list[str]:
        return sorted(self._tools)


class _Deps:
    memory_store = None
    owner = None


def _settings(tmp_path: Path) -> Settings:
    settings = Settings.model_validate({"channels": {"web": {"enabled": True}}})
    settings.agent = default_agent_settings(api_key="sk-test")
    settings.data_root = str(tmp_path / "data")
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    return settings


@pytest.fixture(autouse=True)
def _model_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")


def test_registrar_registers_skill_and_connector_tools(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    extensions = build_extensions(settings)
    tools = _Tools()

    assert extensions.tool_registrar is not None
    extensions.tool_registrar(tools, _Deps())

    for name in PRODUCT_TOOLS:
        assert name in tools, f"{name} 没有进入注册表"


def test_binding_happens_after_registration(tmp_path: Path) -> None:
    """绑定时注册表里必须已经有两个新工具——否则技能会全被误判不可用。"""
    settings = _settings(tmp_path)
    runtime = SkillRuntime()
    extensions = build_extensions(settings, runtime=runtime)
    tools = _Tools()

    assert extensions.tool_registrar is not None
    extensions.tool_registrar(tools, _Deps())

    assert "connector_search" in runtime.toolset
    assert "skill_search" in runtime.toolset
    assert set(runtime.toolset) == set(tools.names())


def test_unconfigured_export_leaves_runtime_unconfigured(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    runtime = SkillRuntime()

    build_extensions(settings, runtime=runtime)

    assert runtime.configured is False
    assert not (Path(settings.data_root) / "skills-mirror").exists()


def test_configured_export_builds_mirror(tmp_path: Path) -> None:
    export = tmp_path / "export"
    (export / "alpha").mkdir(parents=True)
    (export / "alpha" / "SKILL.md").write_text("# Alpha\n\nJust text.\n", encoding="utf-8")
    (export / "alpha" / "skill.yaml").write_text(
        "name: alpha\ndescription: d\n", encoding="utf-8"
    )
    settings = _settings(tmp_path)
    runtime = SkillRuntime()

    build_extensions(settings, skills_dirs=[export], runtime=runtime)

    assert runtime.configured is True
    assert (Path(settings.data_root) / "skills-mirror" / "alpha" / "SKILL.md").is_file()
