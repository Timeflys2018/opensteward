from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from pyclaw.core.agent.factory import create_agent_runner_deps
from pyclaw.infra.settings import Settings, SubAgentSettings
from pyclaw.storage.session.base import InMemorySessionStore


def _settings_with_workspace(
    tmp_path: Path,
    *,
    enabled: bool = True,
    populate_workspace: bool = False,
) -> Settings:
    settings = Settings()
    workspace_root = tmp_path / "ws"
    workspace_root.mkdir()
    settings.workspaces.default = str(workspace_root)

    settings.subagent = SubAgentSettings(
        enabled=enabled,
        personal_subagents_dir=str(tmp_path / "no-personal"),
        managed_subagents_dir=str(tmp_path / "no-managed"),
    )

    if populate_workspace:
        agents_dir = workspace_root / "agents"
        agents_dir.mkdir()
        (agents_dir / "oracle.md").write_text(
            dedent(
                """\
                ---
                name: oracle
                description: Deep reasoning
                ---
                Body.
                """
            ),
            encoding="utf-8",
        )

    return settings


@pytest.mark.asyncio
async def test_sub_agent_tool_registered_when_enabled_and_manifest_present(
    tmp_path: Path,
) -> None:
    settings = _settings_with_workspace(tmp_path, populate_workspace=True)
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())

    assert "sub_agent" in deps.tools
    tool = deps.tools.get("sub_agent")
    assert tool is not None
    assert tool.tool_class == "write"


@pytest.mark.asyncio
async def test_sub_agent_tool_not_registered_when_disabled(tmp_path: Path) -> None:
    settings = _settings_with_workspace(
        tmp_path, enabled=False, populate_workspace=True
    )
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())

    assert "sub_agent" not in deps.tools


@pytest.mark.asyncio
async def test_sub_agent_tool_not_registered_when_registry_empty(
    tmp_path: Path,
) -> None:
    settings = _settings_with_workspace(tmp_path, populate_workspace=False)
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())

    assert "sub_agent" not in deps.tools


@pytest.mark.asyncio
async def test_sub_agent_tool_listed_for_llm(tmp_path: Path) -> None:
    settings = _settings_with_workspace(tmp_path, populate_workspace=True)
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())

    schemas = deps.tools.list_for_llm()
    names = {s["function"]["name"] for s in schemas}
    assert "sub_agent" in names


@pytest.mark.asyncio
async def test_default_subagent_settings_does_not_break_existing_factory(
    tmp_path: Path,
) -> None:
    settings = Settings()
    settings.subagent = SubAgentSettings(
        personal_subagents_dir=str(tmp_path / "no-personal-iso"),
        managed_subagents_dir=str(tmp_path / "no-managed-iso"),
    )
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())

    assert "sub_agent" not in deps.tools
    assert "bash" in deps.tools
    assert "read" in deps.tools
