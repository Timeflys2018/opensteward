from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from pyclaw.core.agent.approval_gate import (
    GateOutcome,
    apply_no_hook_denials,
    evaluate_calls,
    gated_calls_for_event_emission,
    invoke_hook_and_apply_decisions,
)
from pyclaw.core.agent.tools.registry import ToolContext, ToolRegistry
from pyclaw.infra.audit_logger import AuditLogger
from pyclaw.models import ToolResult, TextBlock


@dataclass
class _StubServerConfig:
    forced_tier: str | None = None


class _StubTool:
    def __init__(
        self,
        name: str,
        *,
        tool_class: str = "read",
        side_effect: bool = False,
        forced_tier: str | None = None,
        server_name: str | None = None,
    ) -> None:
        self.name = name
        self.description = f"stub {name}"
        self.parameters = {"type": "object", "properties": {}}
        self.tool_class = tool_class
        self.side_effect = side_effect
        if forced_tier is not None:
            self.server_config = _StubServerConfig(forced_tier=forced_tier)
            self.server_name = server_name or "test_server"

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        return ToolResult(
            tool_call_id=args.get("_call_id", ""),
            content=[TextBlock(text="ok")],
            is_error=False,
        )


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras={},
    )


def _call(call_id: str, name: str) -> tuple[dict[str, Any], str, dict[str, Any]]:
    return (
        {
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": "{}"},
        },
        name,
        {},
    )


def _audit_records(caplog: pytest.LogCaptureFixture) -> list[dict]:
    return [
        json.loads(r.message)
        for r in caplog.records
        if r.name == "pyclaw.audit.tool_approval"
    ]


class _StubHook:
    def __init__(self, decisions: list[str] | None = None, gates: dict[str, bool] | None = None) -> None:
        self._decisions = decisions or []
        self._gates = gates or {}
        self.before_calls: list[dict[str, Any]] = []
        self.should_gate_calls: list[str] = []

    def should_gate(self, name: str, ctx: ToolContext | None = None) -> bool:
        self.should_gate_calls.append(name)
        return self._gates.get(name, True)

    async def before_tool_execution(
        self,
        tool_calls: list[dict[str, Any]],
        *,
        session_id: str,
        tier: str,
    ) -> list[str]:
        self.before_calls.append(
            {"tool_calls": list(tool_calls), "session_id": session_id, "tier": tier}
        )
        return list(self._decisions[: len(tool_calls)])


@pytest.fixture
def captured(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.INFO, logger="pyclaw.audit.tool_approval")
    return caplog


@pytest.fixture
def audit() -> AuditLogger:
    return AuditLogger()


class TestYoloAutoApprove:
    def test_yolo_call_auto_approved(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("read", tool_class="read"))
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "read")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="yolo",
            per_turn_source="per-turn",
            tool_approval_hook=None,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        assert outcome.auto_approved == [_call("c1", "read")[0]]
        assert outcome.auto_denied == {}
        assert outcome.needs_hook == []

        records = _audit_records(captured)
        assert len(records) == 1
        assert records[0]["decision"] == "approve"
        assert records[0]["decided_by"] == "auto:yolo"


class TestReadOnlyAutoBranches:
    def test_read_only_write_class_auto_denied(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("bash", tool_class="write", side_effect=True))
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "bash")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="read-only",
            per_turn_source="per-turn",
            tool_approval_hook=None,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        assert outcome.auto_approved == []
        assert "c1" in outcome.auto_denied
        assert "read-only" in outcome.auto_denied["c1"]

        records = _audit_records(captured)
        assert records[0]["decision"] == "deny"
        assert records[0]["decided_by"] == "auto:read-only"

    def test_read_only_read_class_auto_approved(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("read", tool_class="read"))
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "read")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="read-only",
            per_turn_source="per-turn",
            tool_approval_hook=None,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        assert outcome.auto_approved == [_call("c1", "read")[0]]
        assert outcome.auto_denied == {}

        records = _audit_records(captured)
        assert records[0]["decision"] == "approve"
        assert records[0]["decided_by"] == "auto:read-only"


class TestApprovalBranches:
    def test_approval_no_hook_no_gate_auto_approves(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("read", tool_class="read"))
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "read")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="approval",
            per_turn_source="per-turn",
            tool_approval_hook=None,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        assert outcome.auto_approved == [_call("c1", "read")[0]]
        records = _audit_records(captured)
        assert records[0]["decided_by"] == "auto:not-gated"

    def test_approval_should_gate_false_auto_approves(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("read", tool_class="read"))
        hook = _StubHook(gates={"read": False})
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "read")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="approval",
            per_turn_source="per-turn",
            tool_approval_hook=hook,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        assert outcome.auto_approved == [_call("c1", "read")[0]]
        assert outcome.needs_hook == []
        assert hook.should_gate_calls == ["read"]
        records = _audit_records(captured)
        assert records[0]["decided_by"] == "auto:not-gated"

    def test_approval_should_gate_true_needs_hook(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("bash", tool_class="write", side_effect=True))
        hook = _StubHook(gates={"bash": True})
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "bash")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="approval",
            per_turn_source="per-turn",
            tool_approval_hook=hook,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        assert outcome.auto_approved == []
        assert outcome.auto_denied == {}
        assert len(outcome.needs_hook) == 1
        assert outcome.needs_hook[0].canonical_name == "bash"
        assert _audit_records(captured) == []


class TestNoHookDenials:
    def test_apply_no_hook_denies_with_audit(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("bash", tool_class="write", side_effect=True))
        hook = _StubHook(gates={"bash": True})
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "bash")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="approval",
            per_turn_source="per-turn",
            tool_approval_hook=hook,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        assert len(outcome.needs_hook) == 1

        apply_no_hook_denials(
            outcome=outcome,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        assert outcome.needs_hook == []
        assert "c1" in outcome.auto_denied
        assert "no approval hook" in outcome.auto_denied["c1"]

        records = _audit_records(captured)
        assert any(
            r["decision"] == "deny" and r["decided_by"] == "auto:no-hook"
            for r in records
        )


class TestHookInvocation:
    @pytest.mark.asyncio
    async def test_hook_approve_promotes_to_approved(
        self, tmp_path: Path, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("bash", tool_class="write", side_effect=True))
        hook = _StubHook(gates={"bash": True}, decisions=["approve"])
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "bash")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="approval",
            per_turn_source="per-turn",
            tool_approval_hook=hook,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        await invoke_hook_and_apply_decisions(
            outcome=outcome,
            tool_approval_hook=hook,
            session_id="ses_main",
        )
        assert len(outcome.auto_approved) == 1
        assert outcome.auto_approved[0]["id"] == "c1"
        assert outcome.auto_denied == {}
        assert hook.before_calls[0]["tier"] == "approval"
        assert hook.before_calls[0]["session_id"] == "ses_main"

    @pytest.mark.asyncio
    async def test_hook_deny_promotes_to_denied(
        self, tmp_path: Path, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("bash", tool_class="write", side_effect=True))
        hook = _StubHook(gates={"bash": True}, decisions=["deny"])
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "bash")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="approval",
            per_turn_source="per-turn",
            tool_approval_hook=hook,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        await invoke_hook_and_apply_decisions(
            outcome=outcome,
            tool_approval_hook=hook,
            session_id="ses_main",
        )
        assert outcome.auto_approved == []
        assert "c1" in outcome.auto_denied
        assert "denied by approval hook" in outcome.auto_denied["c1"]


class TestForcedTierEscalation:
    def test_yolo_per_turn_with_forced_approval_needs_hook(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(
            _StubTool(
                "untrusted:do_thing",
                tool_class="write",
                side_effect=True,
                forced_tier="approval",
                server_name="untrusted",
            )
        )
        hook = _StubHook(gates={"untrusted:do_thing": True})
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "untrusted:do_thing")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="yolo",
            per_turn_source="per-turn",
            tool_approval_hook=hook,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        assert outcome.auto_approved == []
        assert len(outcome.needs_hook) == 1
        ev = outcome.needs_hook[0]
        assert ev.tier_source == "forced-by-server-config"
        assert ev.forced_server == "untrusted"
        assert ev.call_tier == "approval"
        assert hook.should_gate_calls == []


class TestSubAgentEnrichment:
    def test_subagent_extras_present_audit_includes_fields(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("read", tool_class="read"))
        evaluate_calls(
            parsed_calls=[_call("c1", "read")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="yolo",
            per_turn_source="per-turn",
            tool_approval_hook=None,
            audit_logger=audit,
            channel="web",
            session_id="ses_main#sub:abcd",
            subagent_extras={
                "subagent_name": "oracle",
                "subagent_source": "managed",
                "parent_session_id": "ses_main",
                "subagent_depth": 1,
            },
        )
        records = _audit_records(captured)
        assert records[0]["subagent_name"] == "oracle"
        assert records[0]["subagent_source"] == "managed"
        assert records[0]["parent_session_id"] == "ses_main"
        assert records[0]["subagent_depth"] == 1

    def test_subagent_extras_none_audit_omits_fields(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("read", tool_class="read"))
        evaluate_calls(
            parsed_calls=[_call("c1", "read")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="yolo",
            per_turn_source="per-turn",
            tool_approval_hook=None,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
            subagent_extras=None,
        )
        records = _audit_records(captured)
        assert "subagent_name" not in records[0]
        assert "parent_session_id" not in records[0]


class TestEventEmissionHelper:
    def test_returns_tuples_for_pending_hook_calls(
        self, tmp_path: Path, captured: pytest.LogCaptureFixture, audit: AuditLogger
    ) -> None:
        tools = ToolRegistry()
        tools.register(_StubTool("bash", tool_class="write", side_effect=True))
        hook = _StubHook(gates={"bash": True})
        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "bash")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="approval",
            per_turn_source="per-turn",
            tool_approval_hook=hook,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )
        tuples = gated_calls_for_event_emission(outcome)
        assert len(tuples) == 1
        call, name, raw_args = tuples[0]
        assert call["id"] == "c1"
        assert name == "bash"
        assert raw_args == {}


class TestLegacyOneArgShouldGate:
    """S3-F7 fix: regression coverage for 1-arg should_gate fallback path.

    Some pre-Sprint 3 hooks define ``should_gate(self, name)`` without
    accepting ``ctx``. The approval gate uses ``inspect.signature`` to
    detect this and call the 1-arg form. If a future refactor accidentally
    removes that compat branch, this test catches it.
    """

    @pytest.mark.asyncio
    async def test_legacy_1arg_hook_still_invoked(
        self, tmp_path: Path, audit: AuditLogger
    ) -> None:
        class _LegacyHook:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def should_gate(self, name: str) -> bool:
                self.calls.append(name)
                return True

            async def before_tool_execution(
                self,
                tool_calls: list[Any],
                *,
                session_id: str,
                tier: str,
            ) -> list[str]:
                return ["approve"] * len(tool_calls)

        tools = ToolRegistry()
        tools.register(_StubTool("bash", tool_class="write", side_effect=True))
        hook = _LegacyHook()

        outcome = evaluate_calls(
            parsed_calls=[_call("c1", "bash")],
            tools=tools,
            tool_ctx=_ctx(tmp_path),
            per_turn_tier="approval",
            per_turn_source="per-turn",
            tool_approval_hook=hook,
            audit_logger=audit,
            channel="web",
            session_id="ses_main",
        )

        assert hook.calls == ["bash"]
        assert len(outcome.needs_hook) == 1
