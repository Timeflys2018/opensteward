from __future__ import annotations

from pathlib import Path

from unione.core.agent.factory import create_agent_runner_deps
from unione.core.agent.runner import AgentRunnerDeps
from unione.core.context_engine import DefaultContextEngine
from unione.infra.settings import Settings
from unione.storage.session.base import InMemorySessionStore
from unione.storage.workspace.file import FileWorkspaceStore


def test_agent_runner_deps_workspace_store_default_none() -> None:
    from unione.core.agent.llm import LLMClient
    from unione.core.agent.tools.registry import ToolRegistry

    deps = AgentRunnerDeps(
        llm=LLMClient(default_model="fake"),
        tools=ToolRegistry(),
    )
    assert deps.workspace_store is None


async def test_factory_passes_workspace_store_to_deps(tmp_path: Path) -> None:
    settings = Settings()
    store_ws = FileWorkspaceStore(base_dir=tmp_path)
    deps = await create_agent_runner_deps(
        settings, InMemorySessionStore(), workspace_store=store_ws
    )
    assert deps.workspace_store is store_ws


async def test_factory_passes_workspace_store_to_engine(tmp_path: Path) -> None:
    settings = Settings()
    store_ws = FileWorkspaceStore(base_dir=tmp_path)
    deps = await create_agent_runner_deps(
        settings, InMemorySessionStore(), workspace_store=store_ws
    )
    assert isinstance(deps.context_engine, DefaultContextEngine)
    assert deps.context_engine._workspace_store is store_ws


async def test_factory_without_workspace_store_engine_has_none() -> None:
    settings = Settings()
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())
    assert deps.workspace_store is None
    assert isinstance(deps.context_engine, DefaultContextEngine)
    assert deps.context_engine._workspace_store is None
