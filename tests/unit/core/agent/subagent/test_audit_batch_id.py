"""Phase 1 F1: ``progress_batch_id`` field in ``subagent_invocation`` audit events.

Per ``openspec/changes/add-multi-agent-delegate-v15-phase1/specs/multi-agent-delegate/spec.md``
ADDED Requirement "progress_batch_id correlates audit events for same-turn fan-out".

These tests verify the audit emission layer reads the field from
``ToolContext.extras`` and conditionally adds it to the JSON payload. They do
NOT test the bucket logic that generates and injects the batch_id — that is
verified by Section 3 integration tests.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from unione.core.agent.subagent import (
    AgentManifest,
    SubAgentRegistry,
    SubAgentTool,
)
from unione.core.agent.subagent.executor import SubAgentRunResult
from unione.core.agent.tools.registry import ToolContext
from unione.infra.settings import SubAgentSettings
from unione.models import TextBlock, ToolResult


@dataclass
class _StubExecutor:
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


def _registry_with_persona(tmp_path: Path) -> SubAgentRegistry:
    md = tmp_path / "agents" / "oracle.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(
        "---\nname: oracle\ndescription: Deep reasoning\n---\nbody",
        encoding="utf-8",
    )
    settings = SubAgentSettings(
        personal_subagents_dir=str(tmp_path / "no-personal"),
        managed_subagents_dir=str(tmp_path / "no-managed"),
    )
    return SubAgentRegistry(settings, workspace_path=tmp_path)


def _ctx(
    tmp_path: Path,
    *,
    extras: dict | None = None,
) -> ToolContext:
    base_extras = {"permission_tier": "approval"}
    if extras:
        base_extras.update(extras)
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras=base_extras,
        subagent_depth=0,
    )


def _build_tool(
    tmp_path: Path,
    *,
    audit_logger: logging.Logger,
) -> SubAgentTool:
    return SubAgentTool(
        executor=_StubExecutor(),
        registry=_registry_with_persona(tmp_path),
        settings=SubAgentSettings(max_depth=1),
        audit_logger=audit_logger,
    )


_UUID4_HEX_RE = re.compile(r"^[0-9a-f]{32}$")


@pytest.mark.asyncio
async def test_single_tool_call_no_batch_id(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """When a single sub_agent call runs (no fan-out), audit MUST NOT include progress_batch_id."""
    audit = logging.getLogger("test.audit.batch.single")
    audit.propagate = True
    tool = _build_tool(tmp_path, audit_logger=audit)

    ctx_without_batch_id = _ctx(tmp_path)
    assert "progress_batch_id" not in ctx_without_batch_id.extras

    with caplog.at_level(logging.INFO, logger="test.audit.batch.single"):
        await tool.execute(
            {"agent_name": "oracle", "task": "x", "_call_id": "c1"},
            ctx_without_batch_id,
        )

    records = [r for r in caplog.records if r.name == "test.audit.batch.single"]
    assert len(records) == 1
    payload = json.loads(records[0].getMessage())
    assert "progress_batch_id" not in payload, (
        "progress_batch_id MUST be absent when context.extras has no batch_id "
        "(single-call mode preserves V1 audit byte-compat)"
    )


@pytest.mark.asyncio
async def test_n_tool_calls_share_batch_id(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """When 3 sub_agent calls share a progress_batch_id in extras, all 3 audit events MUST emit the same value."""
    audit = logging.getLogger("test.audit.batch.share")
    audit.propagate = True
    tool = _build_tool(tmp_path, audit_logger=audit)

    shared_batch_id = "abc123def456abc123def456abc123de"
    assert _UUID4_HEX_RE.match(shared_batch_id)

    with caplog.at_level(logging.INFO, logger="test.audit.batch.share"):
        for call_id in ("c1", "c2", "c3"):
            await tool.execute(
                {"agent_name": "oracle", "task": f"task-{call_id}", "_call_id": call_id},
                _ctx(tmp_path, extras={"progress_batch_id": shared_batch_id}),
            )

    records = [r for r in caplog.records if r.name == "test.audit.batch.share"]
    assert len(records) == 3
    for record in records:
        payload = json.loads(record.getMessage())
        assert payload.get("progress_batch_id") == shared_batch_id, (
            f"each audit event MUST emit shared batch_id, got {payload.get('progress_batch_id')!r}"
        )


@pytest.mark.asyncio
async def test_batch_id_is_uuid4_hex(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """When the audit emits progress_batch_id, it MUST be 32 lowercase hex chars (uuid4().hex format)."""
    import uuid

    audit = logging.getLogger("test.audit.batch.format")
    audit.propagate = True
    tool = _build_tool(tmp_path, audit_logger=audit)

    real_batch_id = uuid.uuid4().hex
    assert _UUID4_HEX_RE.match(real_batch_id), "test fixture: uuid4().hex regex sanity"

    with caplog.at_level(logging.INFO, logger="test.audit.batch.format"):
        await tool.execute(
            {"agent_name": "oracle", "task": "x", "_call_id": "c1"},
            _ctx(tmp_path, extras={"progress_batch_id": real_batch_id}),
        )

    records = [r for r in caplog.records if r.name == "test.audit.batch.format"]
    assert len(records) == 1
    payload = json.loads(records[0].getMessage())
    emitted = payload.get("progress_batch_id")
    assert emitted is not None, "progress_batch_id MUST be present"
    assert _UUID4_HEX_RE.match(emitted), (
        f"progress_batch_id MUST match uuid4 hex format (32 lowercase hex), got {emitted!r}"
    )


@pytest.mark.asyncio
async def test_batch_id_in_each_invocation_event(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """When fan-out batch contains 2 sub_agents, BOTH audit events MUST contain progress_batch_id."""
    audit = logging.getLogger("test.audit.batch.each")
    audit.propagate = True
    tool = _build_tool(tmp_path, audit_logger=audit)

    batch_id = "f" * 32

    with caplog.at_level(logging.INFO, logger="test.audit.batch.each"):
        await tool.execute(
            {"agent_name": "oracle", "task": "alpha", "_call_id": "c1"},
            _ctx(tmp_path, extras={"progress_batch_id": batch_id}),
        )
        await tool.execute(
            {"agent_name": "oracle", "task": "beta", "_call_id": "c2"},
            _ctx(tmp_path, extras={"progress_batch_id": batch_id}),
        )

    records = [r for r in caplog.records if r.name == "test.audit.batch.each"]
    assert len(records) == 2
    for record in records:
        payload = json.loads(record.getMessage())
        assert "progress_batch_id" in payload, (
            "every spawn audit MUST contain progress_batch_id when batch is set"
        )
        assert payload["progress_batch_id"] == batch_id


@pytest.mark.asyncio
async def test_audit_v1_fields_preserved(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """When progress_batch_id is added, all V1 audit fields MUST remain present and unchanged.

    V1 fields verified against tool.py:_emit_spawn_audit (code as of 2026-05-21):
    event, event_type, ts, subagent_name, subagent_source, parent_session_id,
    subagent_depth, outcome, turns, tokens_input, tokens_output, duration_seconds,
    model_used. Conditional: tier_inherited (when extras has permission_tier).
    """
    audit = logging.getLogger("test.audit.batch.v1")
    audit.propagate = True
    tool = _build_tool(tmp_path, audit_logger=audit)

    batch_id = "0" * 32

    with caplog.at_level(logging.INFO, logger="test.audit.batch.v1"):
        await tool.execute(
            {"agent_name": "oracle", "task": "x", "_call_id": "c1"},
            _ctx(tmp_path, extras={"progress_batch_id": batch_id}),
        )

    records = [r for r in caplog.records if r.name == "test.audit.batch.v1"]
    assert len(records) == 1
    payload = json.loads(records[0].getMessage())

    expected_v1_fields = {
        "event": "subagent_invocation",
        "event_type": "subagent_spawn",
        "subagent_name": "oracle",
        "subagent_source": "workspace",
        "parent_session_id": "ses_main",
        "subagent_depth": 1,
        "outcome": "success",
        "turns": 2,
        "tokens_input": 100,
        "tokens_output": 50,
        "duration_seconds": 1.5,
    }
    for key, expected in expected_v1_fields.items():
        assert key in payload, f"V1 field {key!r} missing from audit payload"
        assert payload[key] == expected, (
            f"V1 field {key!r}: expected {expected!r}, got {payload[key]!r}"
        )

    assert "ts" in payload
    assert payload["ts"].endswith("Z"), f"ts MUST be ISO 8601 Z, got {payload['ts']!r}"
    assert payload.get("model_used"), "model_used MUST be non-empty"
    assert payload.get("tier_inherited") == "approval", (
        "tier_inherited MUST equal 'approval' when extras has permission_tier"
    )
    assert payload.get("progress_batch_id") == batch_id
