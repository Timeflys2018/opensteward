from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from pyclaw.core.agent.subagent import (
    AgentManifest,
    SubAgentExecutor,
    SubAgentRegistry,
    SubAgentTool,
)
from pyclaw.core.agent.subagent.executor import SubAgentRunResult
from pyclaw.core.agent.tools.registry import (
    Tool,
    ToolContext,
    ToolRegistry,
    text_result,
)
from pyclaw.infra.settings import SubAgentSettings
from pyclaw.models import TextBlock, ToolResult


@dataclass
class _StubExecutor:
    return_value: SubAgentRunResult | None = None
    captured_calls: list[tuple[str, str, ToolContext, str]] = field(
        default_factory=list
    )

    async def run(
        self,
        manifest: AgentManifest,
        task: str,
        parent_ctx: ToolContext,
        *,
        call_id: str = "",
    ) -> SubAgentRunResult:
        self.captured_calls.append((manifest.name, task, parent_ctx, call_id))
        if self.return_value is not None:
            return self.return_value
        return SubAgentRunResult(
            tool_result=ToolResult(
                tool_call_id=call_id,
                content=[TextBlock(text=f"sub-agent {manifest.name} responded")],
                is_error=False,
            ),
            outcome="success",
            turns=2,
            tokens_input=100,
            tokens_output=50,
            duration_seconds=1.5,
            model_used=manifest.model or "default-model",
        )


def _registry_with_persona(
    tmp_path: Path, *, name: str = "oracle", description: str = "Deep reasoning"
) -> SubAgentRegistry:
    md = tmp_path / "agents" / f"{name}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(
        f"---\nname: {name}\ndescription: {description}\n---\nbody",
        encoding="utf-8",
    )
    settings = SubAgentSettings(
        personal_subagents_dir=str(tmp_path / "no-personal"),
        managed_subagents_dir=str(tmp_path / "no-managed"),
    )
    return SubAgentRegistry(settings, workspace_path=tmp_path)


def _ctx(tmp_path: Path, *, depth: int = 0) -> ToolContext:
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras={"permission_tier": "approval"},
        subagent_depth=depth,
    )


def _settings(max_depth: int = 1) -> SubAgentSettings:
    return SubAgentSettings(max_depth=max_depth)


def _build_tool(
    tmp_path: Path,
    *,
    executor: _StubExecutor,
    max_depth: int = 1,
    settings: SubAgentSettings | None = None,
    audit_logger: logging.Logger | None = None,
) -> tuple[SubAgentTool, SubAgentRegistry]:
    registry = _registry_with_persona(tmp_path)
    tool = SubAgentTool(
        executor=executor,
        registry=registry,
        settings=settings or _settings(max_depth=max_depth),
        audit_logger=audit_logger,
    )
    return tool, registry


@pytest.mark.asyncio
class TestSubAgentToolBasics:
    async def test_tool_class_and_side_effect(self, tmp_path: Path) -> None:
        tool, _ = _build_tool(tmp_path, executor=_StubExecutor())
        assert tool.tool_class == "write"
        assert tool.side_effect is True
        assert tool.name == "sub_agent"

    async def test_parameters_schema_requires_agent_name_and_task(
        self, tmp_path: Path
    ) -> None:
        tool, _ = _build_tool(tmp_path, executor=_StubExecutor())
        params = tool.parameters
        assert params["type"] == "object"
        assert set(params["required"]) == {"agent_name", "task"}
        assert "agent_name" in params["properties"]
        assert "task" in params["properties"]
        assert "context_hint" in params["properties"]

    async def test_description_lists_available_personas(self, tmp_path: Path) -> None:
        tool, _ = _build_tool(tmp_path, executor=_StubExecutor())
        assert "oracle" in tool.description
        assert "Deep reasoning" in tool.description

    async def test_can_be_registered_in_tool_registry(self, tmp_path: Path) -> None:
        tool, _ = _build_tool(tmp_path, executor=_StubExecutor())
        registry = ToolRegistry()
        registry.register(tool)
        assert "sub_agent" in registry


@pytest.mark.asyncio
class TestDepthGate:
    async def test_depth_at_max_rejects(self, tmp_path: Path) -> None:
        executor = _StubExecutor()
        tool, _ = _build_tool(tmp_path, executor=executor)

        result = await tool.execute(
            {"agent_name": "oracle", "task": "x", "_call_id": "c1"},
            _ctx(tmp_path, depth=1),
        )

        assert result.is_error
        assert "max sub-agent depth" in result.content[0].text
        assert executor.captured_calls == []

    async def test_depth_below_max_proceeds(self, tmp_path: Path) -> None:
        executor = _StubExecutor()
        tool, _ = _build_tool(tmp_path, executor=executor)

        result = await tool.execute(
            {"agent_name": "oracle", "task": "x", "_call_id": "c1"},
            _ctx(tmp_path, depth=0),
        )

        assert not result.is_error
        assert len(executor.captured_calls) == 1


@pytest.mark.asyncio
class TestUnknownAgentEnumeration:
    async def test_unknown_agent_returns_available_list(self, tmp_path: Path) -> None:
        executor = _StubExecutor()
        tool, _ = _build_tool(tmp_path, executor=executor)

        result = await tool.execute(
            {"agent_name": "missing", "task": "x", "_call_id": "c1"},
            _ctx(tmp_path),
        )

        assert result.is_error
        text = result.content[0].text
        assert "missing" in text
        assert "available: oracle" in text
        assert executor.captured_calls == []

    async def test_unknown_agent_with_empty_registry(self, tmp_path: Path) -> None:
        registry = SubAgentRegistry(
            SubAgentSettings(
                personal_subagents_dir=str(tmp_path / "no-personal"),
                managed_subagents_dir=str(tmp_path / "no-managed"),
            ),
            workspace_path=tmp_path,
        )
        tool = SubAgentTool(
            executor=_StubExecutor(),
            registry=registry,
            settings=_settings(),
        )

        result = await tool.execute(
            {"agent_name": "oracle", "task": "x", "_call_id": "c1"},
            _ctx(tmp_path),
        )

        assert result.is_error
        assert "available: (none)" in result.content[0].text


@pytest.mark.asyncio
class TestSuccessfulSpawn:
    async def test_executor_called_and_result_passed_through(
        self, tmp_path: Path
    ) -> None:
        executor = _StubExecutor()
        tool, _ = _build_tool(tmp_path, executor=executor)

        result = await tool.execute(
            {"agent_name": "oracle", "task": "design auth", "_call_id": "c1"},
            _ctx(tmp_path),
        )

        assert not result.is_error
        assert "sub-agent oracle responded" in result.content[0].text
        assert len(executor.captured_calls) == 1
        name, task, ctx, call_id = executor.captured_calls[0]
        assert name == "oracle"
        assert task == "design auth"
        assert call_id == "c1"


@pytest.mark.asyncio
class TestAuditLogEmission:
    async def test_spawn_emits_subagent_invocation(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        audit = logging.getLogger("test.audit.success")
        audit.propagate = True
        executor = _StubExecutor()
        tool, _ = _build_tool(tmp_path, executor=executor, audit_logger=audit)

        with caplog.at_level(logging.INFO, logger="test.audit.success"):
            await tool.execute(
                {"agent_name": "oracle", "task": "x", "_call_id": "c1"},
                _ctx(tmp_path),
            )

        records = [
            r for r in caplog.records if r.name == "test.audit.success"
        ]
        assert len(records) == 1
        payload = json.loads(records[0].getMessage())
        assert payload["event"] == "subagent_invocation"
        assert payload["event_type"] == "subagent_spawn"
        assert payload["subagent_name"] == "oracle"
        assert payload["subagent_source"] == "workspace"
        assert payload["parent_session_id"] == "ses_main"
        assert payload["subagent_depth"] == 1
        assert payload["outcome"] == "success"
        assert payload["turns"] == 2
        assert payload["tokens_input"] == 100
        assert payload["tokens_output"] == 50
        assert payload["model_used"] != ""
        assert payload["tier_inherited"] == "approval"

    async def test_depth_exceeded_emits_audit(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        audit = logging.getLogger("test.audit.depth")
        audit.propagate = True
        tool, _ = _build_tool(tmp_path, executor=_StubExecutor(), audit_logger=audit)

        with caplog.at_level(logging.INFO, logger="test.audit.depth"):
            await tool.execute(
                {"agent_name": "oracle", "task": "x", "_call_id": "c1"},
                _ctx(tmp_path, depth=1),
            )

        records = [r for r in caplog.records if r.name == "test.audit.depth"]
        assert len(records) == 1
        payload = json.loads(records[0].getMessage())
        assert payload["outcome"] == "depth_exceeded"
        assert payload["turns"] == 0
        assert "error_message" in payload
