from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from unione.core.agent.handoff_store import PendingHandoffStore
from unione.core.agent.handoff_supervisor import HandoffSupervisor
from unione.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from unione.core.agent.subagent.executor import SubAgentExecutor
from unione.core.agent.subagent.tool import SubAgentTool
from unione.infra.settings import SubAgentSettings
from unione.models import TextBlock, ToolResult


class _ScriptedExecutorReturn:
    def __init__(self, *, metadata: dict | None = None) -> None:
        self._metadata = metadata

    async def run(
        self, manifest, task: str, parent_ctx, *, call_id: str = ""
    ):
        from unione.core.agent.subagent.executor import SubAgentRunResult

        return SubAgentRunResult(
            tool_result=ToolResult(
                tool_call_id=call_id,
                content=[TextBlock(text=f"sub-agent {manifest.name} done")],
                is_error=False,
                metadata=self._metadata,
            ),
            outcome="success",
            turns=1,
            tokens_input=0,
            tokens_output=0,
            duration_seconds=0.1,
            model_used="m",
        )


class _FakeRegistry:
    def __init__(self, manifests: list) -> None:
        self._manifests = manifests

    def list_all(self) -> list:
        return list(self._manifests)

    def get(self, name: str):
        for m in self._manifests:
            if m.name == name:
                return m
        return None


def _ctx(tmp_path: Path, *, supervisor: HandoffSupervisor | None = None) -> ToolContext:
    extras: dict[str, Any] = {}
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras=extras,
        sandbox_policy=object(),
        subagent_depth=0,
    )


def _sub_agent_call(*, call_id: str, agent_name: str, task: str) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "sub_agent",
            "arguments": json.dumps({"agent_name": agent_name, "task": task}),
        },
    }


def _make_subagent_tool(metadata: dict | None) -> SubAgentTool:
    from unione.core.agent.subagent import AgentManifest

    manifest = AgentManifest.model_validate(
        {"name": "reviewer", "description": "Reviews code"}
    )
    registry = _FakeRegistry([manifest])
    fake_executor = _ScriptedExecutorReturn(metadata=metadata)
    return SubAgentTool(
        executor=fake_executor,
        registry=registry,
        settings=SubAgentSettings(),
    )


class TestRunBucketHonorsHandoffExtras:
    @pytest.mark.asyncio
    async def test_per_call_handoff_extras_propagate_to_sub_agent_ctx(
        self, tmp_path: Path
    ) -> None:
        captured_extras: dict[str, Any] = {}

        from unione.core.agent.subagent.executor import SubAgentRunResult

        class _CapturingExecutor:
            async def run(self, manifest, task, parent_ctx, *, call_id=""):
                captured_extras.update(parent_ctx.extras)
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
                    duration_seconds=0.0,
                    model_used="m",
                )

        from unione.core.agent.subagent import AgentManifest

        manifest = AgentManifest.model_validate(
            {"name": "reviewer", "description": "Reviews code"}
        )
        tool = SubAgentTool(
            executor=_CapturingExecutor(),
            registry=_FakeRegistry([manifest]),
            settings=SubAgentSettings(),
        )
        registry = ToolRegistry()
        registry.register(tool)

        ctx = _ctx(tmp_path)
        ctx.extras["pending_handoff_dispatch_extras"] = {
            "c1": {
                "handoff_chain_id": "test-chain",
                "handoff_hop_index": 1,
                "effective_hop_index": 1,
            }
        }

        await execute_tool_calls(
            registry,
            [
                _sub_agent_call(
                    call_id="c1", agent_name="reviewer", task="review"
                )
            ],
            ctx,
        )

        assert captured_extras.get("handoff_chain_id") == "test-chain"
        assert captured_extras.get("handoff_hop_index") == 1
        assert captured_extras.get("effective_hop_index") == 1


class TestSpawnAuditCarriesChainFields:
    @pytest.mark.asyncio
    async def test_audit_emits_chain_fields_when_present_in_extras(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        import logging

        from unione.core.agent.subagent import AgentManifest

        caplog.set_level(logging.INFO, logger="unione.audit.subagent")
        manifest = AgentManifest.model_validate(
            {"name": "reviewer", "description": "Reviews code"}
        )
        tool = SubAgentTool(
            executor=_ScriptedExecutorReturn(),
            registry=_FakeRegistry([manifest]),
            settings=SubAgentSettings(),
        )
        registry = ToolRegistry()
        registry.register(tool)

        ctx = _ctx(tmp_path)
        ctx.extras["pending_handoff_dispatch_extras"] = {
            "c1": {
                "handoff_chain_id": "test-chain",
                "handoff_hop_index": 1,
                "effective_hop_index": 1,
                "merged_from_chains": ["chain-a", "chain-b"],
            }
        }

        await execute_tool_calls(
            registry,
            [_sub_agent_call(call_id="c1", agent_name="reviewer", task="review")],
            ctx,
        )

        events = [
            json.loads(r.message)
            for r in caplog.records
            if r.name == "unione.audit.subagent"
        ]
        spawn_events = [e for e in events if e.get("event") == "subagent_invocation"]
        assert len(spawn_events) >= 1
        e = spawn_events[0]
        assert e["handoff_chain_id"] == "test-chain"
        assert e["handoff_hop_index"] == 1
        assert e["effective_hop_index"] == 1
        assert e["merged_from_chains"] == ["chain-a", "chain-b"]


class TestSpawnAuditOmitsChainFieldsWhenAbsent:
    @pytest.mark.asyncio
    async def test_audit_omits_chain_fields_for_fresh_dispatch(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        import logging

        from unione.core.agent.subagent import AgentManifest

        caplog.set_level(logging.INFO, logger="unione.audit.subagent")
        manifest = AgentManifest.model_validate(
            {"name": "reviewer", "description": "Reviews code"}
        )
        tool = SubAgentTool(
            executor=_ScriptedExecutorReturn(),
            registry=_FakeRegistry([manifest]),
            settings=SubAgentSettings(),
        )
        registry = ToolRegistry()
        registry.register(tool)

        ctx = _ctx(tmp_path)

        await execute_tool_calls(
            registry,
            [_sub_agent_call(call_id="c1", agent_name="reviewer", task="review")],
            ctx,
        )

        events = [
            json.loads(r.message)
            for r in caplog.records
            if r.name == "unione.audit.subagent"
        ]
        spawn_events = [e for e in events if e.get("event") == "subagent_invocation"]
        assert len(spawn_events) >= 1
        e = spawn_events[0]
        assert "handoff_chain_id" not in e
        assert "handoff_hop_index" not in e
        assert "effective_hop_index" not in e
        assert "merged_from_chains" not in e


class TestSupervisorPickupAcrossTurns:
    @pytest.mark.asyncio
    async def test_metadata_inserted_then_propagated_next_turn(
        self, tmp_path: Path
    ) -> None:
        store = PendingHandoffStore()
        supervisor = HandoffSupervisor(store=store)
        supervisor.increment_turn("ses_main")

        handoff_metadata = {
            "handoff_request": {
                "target": "reviewer",
                "task": "review the diff for security",
                "context_hint": None,
                "source_subagent": "coder",
                "source_sub_session_id": "ses_main#sub:abcdef123456",
                "source_chain_id": "chain-xyz",
                "source_hop_index": 0,
                "source_effective_hop_index": 0,
            }
        }

        results = [
            ToolResult(
                tool_call_id="c1",
                content=[TextBlock(text="coder done")],
                is_error=False,
                metadata=handoff_metadata,
            )
        ]
        n = await supervisor.insert_from_tool_results(
            session_id="ses_main", results=results
        )
        assert n == 1

        supervisor.increment_turn("ses_main")
        sub_agent_call = _sub_agent_call(
            call_id="dispatch-1",
            agent_name="reviewer",
            task="review the diff for security",
        )
        extras, _ = await supervisor.resolve_dispatch_extras(
            session_id="ses_main",
            sub_agent_calls=[sub_agent_call],
        )
        assert "dispatch-1" in extras
        assert extras["dispatch-1"].handoff_chain_id == "chain-xyz"
        assert extras["dispatch-1"].handoff_hop_index == 1
