from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from unione.core.agent.subagent import AgentManifest
from unione.core.agent.subagent.executor import SubAgentRunResult
from unione.core.agent.subagent.tool import SubAgentTool
from unione.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from unione.infra.settings import SubAgentSettings
from unione.models import TextBlock, ToolResult


class _StubExecutor:
    async def run(self, manifest, task, parent_ctx, *, call_id=""):
        return SubAgentRunResult(
            tool_result=ToolResult(
                tool_call_id=call_id,
                content=[TextBlock(text="ok")],
                is_error=False,
            ),
            outcome="success",
            turns=1,
            tokens_input=0,
            tokens_output=0,
            duration_seconds=0.1,
            model_used="m",
        )


class _FakeRegistry:
    def __init__(self, manifests: list[AgentManifest]) -> None:
        self._manifests = manifests

    def list_all(self) -> list:
        return list(self._manifests)

    def get(self, name: str):
        for m in self._manifests:
            if m.name == name:
                return m
        return None


def _ctx(tmp_path: Path, *, extras: dict | None = None) -> ToolContext:
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras=dict(extras or {}),
        sandbox_policy=object(),
        subagent_depth=0,
    )


def _sub_agent_call(call_id: str = "c1") -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "sub_agent",
            "arguments": json.dumps({"agent_name": "reviewer", "task": "review"}),
        },
    }


def _make_tool() -> SubAgentTool:
    manifest = AgentManifest.model_validate(
        {"name": "reviewer", "description": "Reviews code"}
    )
    return SubAgentTool(
        executor=_StubExecutor(),
        registry=_FakeRegistry([manifest]),
        settings=SubAgentSettings(),
    )


def _audit_events(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [
        json.loads(r.message)
        for r in caplog.records
        if r.name == "unione.audit.subagent"
    ]


class TestEmitAuditConditionalFields:
    @pytest.mark.asyncio
    async def test_handoff_chain_id_in_audit_when_extras_set(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger="unione.audit.subagent")
        registry = ToolRegistry()
        registry.register(_make_tool())
        ctx = _ctx(tmp_path)
        ctx.extras["pending_handoff_dispatch_extras"] = {
            "c1": {
                "handoff_chain_id": "chain-xyz",
                "handoff_hop_index": 2,
                "effective_hop_index": 2,
            }
        }
        await execute_tool_calls(registry, [_sub_agent_call()], ctx)

        spawn = next(
            e for e in _audit_events(caplog)
            if e.get("event") == "subagent_invocation"
        )
        assert spawn["handoff_chain_id"] == "chain-xyz"
        assert spawn["handoff_hop_index"] == 2
        assert spawn["effective_hop_index"] == 2

    @pytest.mark.asyncio
    async def test_handoff_fields_absent_when_no_extras(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger="unione.audit.subagent")
        registry = ToolRegistry()
        registry.register(_make_tool())
        ctx = _ctx(tmp_path)
        await execute_tool_calls(registry, [_sub_agent_call()], ctx)

        spawn = next(
            e for e in _audit_events(caplog)
            if e.get("event") == "subagent_invocation"
        )
        assert "handoff_chain_id" not in spawn
        assert "handoff_hop_index" not in spawn
        assert "effective_hop_index" not in spawn
        assert "merged_from_chains" not in spawn

    @pytest.mark.asyncio
    async def test_merged_from_chains_in_audit(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger="unione.audit.subagent")
        registry = ToolRegistry()
        registry.register(_make_tool())
        ctx = _ctx(tmp_path)
        ctx.extras["pending_handoff_dispatch_extras"] = {
            "c1": {
                "handoff_chain_id": "merged-chain",
                "handoff_hop_index": 0,
                "effective_hop_index": 3,
                "merged_from_chains": ["chain-a", "chain-b", "chain-c"],
            }
        }
        await execute_tool_calls(registry, [_sub_agent_call()], ctx)

        spawn = next(
            e for e in _audit_events(caplog)
            if e.get("event") == "subagent_invocation"
        )
        assert spawn["merged_from_chains"] == ["chain-a", "chain-b", "chain-c"]
        assert spawn["effective_hop_index"] == 3
        assert spawn["handoff_hop_index"] == 0

    @pytest.mark.asyncio
    async def test_v1_phase1_phase2_fields_preserved_alongside_chain_fields(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger="unione.audit.subagent")
        registry = ToolRegistry()
        registry.register(_make_tool())
        ctx = _ctx(tmp_path, extras={"permission_tier": "approval"})
        ctx.extras["pending_handoff_dispatch_extras"] = {
            "c1": {
                "handoff_chain_id": "chain-1",
                "handoff_hop_index": 1,
                "effective_hop_index": 1,
            }
        }
        await execute_tool_calls(registry, [_sub_agent_call()], ctx)

        spawn = next(
            e for e in _audit_events(caplog)
            if e.get("event") == "subagent_invocation"
        )
        for required_v1_field in (
            "event",
            "ts",
            "subagent_name",
            "subagent_source",
            "parent_session_id",
            "subagent_depth",
            "outcome",
            "turns",
            "tokens_input",
            "tokens_output",
            "duration_seconds",
            "model_used",
        ):
            assert required_v1_field in spawn, (
                f"V1 audit field {required_v1_field!r} missing from {spawn!r}"
            )
        assert spawn["tier_inherited"] == "approval"
        assert spawn["handoff_chain_id"] == "chain-1"
