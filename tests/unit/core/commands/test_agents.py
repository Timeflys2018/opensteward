from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from textwrap import dedent
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from pyclaw.core.agent.subagent import (
    AgentManifest,
    SubAgentExecutor,
    SubAgentRegistry,
    SubAgentTool,
)
from pyclaw.core.agent.tools.registry import ToolRegistry
from pyclaw.core.commands.agents import cmd_agents
from pyclaw.infra.settings import Settings, SubAgentSettings


def _write_manifest(
    tmp_path: Path,
    *,
    layer: str = "agents",
    name: str = "oracle",
    description: str = "Deep reasoning",
) -> None:
    md = tmp_path / layer / f"{name}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(
        dedent(
            f"""\
            ---
            name: {name}
            description: {description}
            ---
            Body.
            """
        ),
        encoding="utf-8",
    )


def _build_ctx(
    tmp_path: Path,
    *,
    populate: bool = True,
    enabled: bool = True,
    queue_idle: bool = True,
) -> tuple[Any, AsyncMock]:
    settings = Settings()
    workspace_root = tmp_path / "ws"
    workspace_root.mkdir()
    settings.workspaces.default = str(workspace_root)
    settings.subagent = SubAgentSettings(
        enabled=enabled,
        personal_subagents_dir=str(tmp_path / "no-personal"),
        managed_subagents_dir=str(tmp_path / "no-managed"),
    )
    settings.agent.default_model = "anthropic/claude-opus-4-7"

    if populate:
        _write_manifest(workspace_root)

    tools = ToolRegistry()
    if populate and enabled:
        registry = SubAgentRegistry(
            settings.subagent, workspace_path=workspace_root
        )
        executor = SubAgentExecutor(
            tool_registry=tools,
            settings=settings.subagent,
            llm_client=MagicMock(default_model="anthropic/claude-opus-4-7"),
        )
        tools.register(
            SubAgentTool(
                executor=executor,
                registry=registry,
                settings=settings.subagent,
            )
        )

    deps = MagicMock()
    deps.tools = tools
    reply = AsyncMock()

    queue = MagicMock()
    queue.is_idle = MagicMock(return_value=queue_idle)

    ctx = MagicMock()
    ctx.deps = deps
    ctx.settings = settings
    ctx.workspace_base = str(workspace_root)
    ctx.workspace_id = ""
    ctx.session_id = "ses_test"
    ctx.session_key = "user_test"
    ctx.channel = "web"
    ctx.session_queue = queue
    ctx.queue_registry = None
    ctx.reply = reply
    return ctx, reply


@pytest.mark.asyncio
async def test_no_args_shows_usage(tmp_path: Path) -> None:
    ctx, reply = _build_ctx(tmp_path, populate=False)
    await cmd_agents("", ctx)
    assert "list" in reply.await_args[0][0]
    assert "info" in reply.await_args[0][0]
    assert "reload" in reply.await_args[0][0]


@pytest.mark.asyncio
async def test_list_shows_personas_with_source_labels(tmp_path: Path) -> None:
    ctx, reply = _build_ctx(tmp_path, populate=True)
    await cmd_agents("list", ctx)
    msg = reply.await_args[0][0]
    assert "[workspace]" in msg
    assert "oracle" in msg
    assert "Deep reasoning" in msg


@pytest.mark.asyncio
async def test_info_known_agent(tmp_path: Path) -> None:
    ctx, reply = _build_ctx(tmp_path, populate=True)
    await cmd_agents("info oracle", ctx)
    msg = reply.await_args[0][0]
    assert "oracle" in msg
    assert "workspace" in msg
    assert "anthropic/claude-opus-4-7" in msg


@pytest.mark.asyncio
async def test_info_unknown_agent(tmp_path: Path) -> None:
    ctx, reply = _build_ctx(tmp_path, populate=True)
    await cmd_agents("info missing", ctx)
    msg = reply.await_args[0][0]
    assert "missing" in msg
    assert "可用" in msg or "available" in msg.lower()
    assert "oracle" in msg


@pytest.mark.asyncio
async def test_reload_picks_up_new_manifest(tmp_path: Path) -> None:
    ctx, reply = _build_ctx(tmp_path, populate=True)
    workspace = Path(ctx.workspace_base)
    _write_manifest(workspace, name="librarian", description="Researcher")

    await cmd_agents("reload", ctx)
    msg = reply.await_args[0][0]
    assert "重载完成" in msg
    assert "2" in msg

    reply.reset_mock()
    await cmd_agents("list", ctx)
    list_msg = reply.await_args[0][0]
    assert "librarian" in list_msg


@pytest.mark.asyncio
async def test_reload_rejected_when_busy(tmp_path: Path) -> None:
    ctx, reply = _build_ctx(tmp_path, populate=True, queue_idle=False)
    await cmd_agents("reload", ctx)
    msg = reply.await_args[0][0]
    assert "任务运行中" in msg or "/stop" in msg


@pytest.mark.asyncio
async def test_no_manifests_message(tmp_path: Path) -> None:
    ctx, reply = _build_ctx(tmp_path, populate=False)
    await cmd_agents("list", ctx)
    msg = reply.await_args[0][0]
    assert "Sub-agent registry is empty" in msg or "registry is empty" in msg.lower()


@pytest.mark.asyncio
async def test_disabled_message(tmp_path: Path) -> None:
    ctx, reply = _build_ctx(tmp_path, populate=False, enabled=False)
    await cmd_agents("list", ctx)
    msg = reply.await_args[0][0]
    assert "disabled" in msg.lower()
