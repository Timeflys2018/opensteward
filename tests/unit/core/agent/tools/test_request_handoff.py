from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from unione.core.agent.subagent.manifest import AgentManifest
from unione.core.agent.tools.registry import ToolContext
from unione.core.agent.tools.request_handoff import RequestHandoffTool


def _ctx(
    tmp_path: Path,
    *,
    extras: dict | None = None,
    abort: asyncio.Event | None = None,
) -> ToolContext:
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main#sub:abc123def456",
        abort=abort or asyncio.Event(),
        extras=dict(extras or {}),
    )


class _FakeRegistry:
    def __init__(self, manifests: list[AgentManifest]) -> None:
        self._manifests = manifests

    def list_all(self) -> list[AgentManifest]:
        return list(self._manifests)


def _manifest(name: str, **overrides) -> AgentManifest:
    fields = {"name": name, "description": f"Test agent {name}"}
    fields.update(overrides)
    return AgentManifest.model_validate(fields)


def _tool() -> RequestHandoffTool:
    return RequestHandoffTool()


class TestSchema:
    def test_tool_metadata(self) -> None:
        t = _tool()
        assert t.name == "request_handoff"
        assert t.tool_class == "read"
        assert t.side_effect is False

    def test_schema_target_task_required(self) -> None:
        t = _tool()
        assert t.parameters["required"] == ["target", "task"]
        props = t.parameters["properties"]
        assert "target" in props
        assert "task" in props
        assert "context_hint" in props
        assert props["task"]["minLength"] == 8
        assert props["task"]["maxLength"] == 8192


class TestFormatValidation:
    @pytest.mark.asyncio
    async def test_target_pattern_rejected(self, tmp_path: Path) -> None:
        ctx = _ctx(tmp_path)
        result = await _tool().execute(
            {"_call_id": "1", "target": "Reviewer", "task": "review the diff"}, ctx
        )
        assert result.is_error
        assert "target" in result.content[0].text
        assert "handoff_request_seen" not in ctx.extras

    @pytest.mark.asyncio
    async def test_target_with_special_chars_rejected(
        self, tmp_path: Path
    ) -> None:
        ctx = _ctx(tmp_path)
        result = await _tool().execute(
            {"_call_id": "1", "target": "$reviewer", "task": "review the diff"},
            ctx,
        )
        assert result.is_error
        assert "handoff_request_seen" not in ctx.extras

    @pytest.mark.asyncio
    async def test_task_too_short_rejected(self, tmp_path: Path) -> None:
        ctx = _ctx(tmp_path)
        result = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "short"}, ctx
        )
        assert result.is_error
        assert "≥8 codepoints" in result.content[0].text or "8 codepoints" in result.content[0].text
        assert "handoff_request_seen" not in ctx.extras

    @pytest.mark.asyncio
    async def test_task_too_long_rejected(self, tmp_path: Path) -> None:
        ctx = _ctx(tmp_path)
        result = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "a" * 9000}, ctx
        )
        assert result.is_error
        assert "8192" in result.content[0].text

    @pytest.mark.asyncio
    async def test_task_low_entropy_rejected(self, tmp_path: Path) -> None:
        ctx = _ctx(tmp_path)
        result = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "aaaaaaaa"}, ctx
        )
        assert result.is_error
        assert "distinct" in result.content[0].text

    @pytest.mark.asyncio
    async def test_context_hint_too_long_rejected(self, tmp_path: Path) -> None:
        ctx = _ctx(tmp_path)
        result = await _tool().execute(
            {
                "_call_id": "1",
                "target": "reviewer",
                "task": "review the diff for security",
                "context_hint": "a" * 20000,
            },
            ctx,
        )
        assert result.is_error
        assert "context_hint" in result.content[0].text


class TestRegistryValidation:
    @pytest.mark.asyncio
    async def test_target_not_in_registry_rejected(self, tmp_path: Path) -> None:
        registry = _FakeRegistry([_manifest("reviewer")])
        ctx = _ctx(
            tmp_path,
            extras={"subagent_registry": registry, "subagent_manifest": _manifest("coder")},
        )
        result = await _tool().execute(
            {"_call_id": "1", "target": "summarizer", "task": "review the diff for security"},
            ctx,
        )
        assert result.is_error
        assert "summarizer" in result.content[0].text
        assert "available: reviewer" in result.content[0].text
        assert ctx.extras.get("handoff_request_seen") is True
        assert "pending_handoff" not in ctx.extras

    @pytest.mark.asyncio
    async def test_target_in_registry_passes(self, tmp_path: Path) -> None:
        registry = _FakeRegistry([_manifest("reviewer"), _manifest("coder")])
        ctx = _ctx(
            tmp_path,
            extras={"subagent_registry": registry, "subagent_manifest": _manifest("coder")},
        )
        result = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "review the diff for security"},
            ctx,
        )
        assert not result.is_error
        assert ctx.extras["pending_handoff"]["target"] == "reviewer"


class TestWhitelistValidation:
    @pytest.mark.asyncio
    async def test_target_not_in_whitelist_rejected(self, tmp_path: Path) -> None:
        registry = _FakeRegistry([_manifest("reviewer"), _manifest("summarizer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest(
                    "coder",
                    can_handoff_to=["reviewer"],
                    allowed_tools=["request_handoff"],
                ),
            },
        )
        result = await _tool().execute(
            {"_call_id": "1", "target": "summarizer", "task": "review the diff for security"},
            ctx,
        )
        assert result.is_error
        assert "summarizer" in result.content[0].text
        assert "whitelist" in result.content[0].text.lower()
        assert "pending_handoff" not in ctx.extras

    @pytest.mark.asyncio
    async def test_can_handoff_to_none_allows_any(self, tmp_path: Path) -> None:
        registry = _FakeRegistry([_manifest("reviewer"), _manifest("summarizer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("coder"),
            },
        )
        result = await _tool().execute(
            {"_call_id": "1", "target": "summarizer", "task": "review the diff for security"},
            ctx,
        )
        assert not result.is_error
        assert ctx.extras["pending_handoff"]["target"] == "summarizer"


class TestDedup:
    @pytest.mark.asyncio
    async def test_first_attempt_wins_after_failure(self, tmp_path: Path) -> None:
        registry = _FakeRegistry([_manifest("reviewer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("coder"),
            },
        )
        first = await _tool().execute(
            {"_call_id": "1", "target": "nonexistent", "task": "review the diff for security"},
            ctx,
        )
        assert first.is_error
        assert ctx.extras.get("handoff_request_seen") is True

        second = await _tool().execute(
            {"_call_id": "2", "target": "reviewer", "task": "review the diff for security"},
            ctx,
        )
        assert second.is_error
        assert "already attempted" in second.content[0].text
        assert "pending_handoff" not in ctx.extras

    @pytest.mark.asyncio
    async def test_first_success_blocks_subsequent(self, tmp_path: Path) -> None:
        registry = _FakeRegistry([_manifest("reviewer"), _manifest("summarizer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("coder"),
            },
        )
        first = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "review the diff for security"},
            ctx,
        )
        assert not first.is_error

        second = await _tool().execute(
            {"_call_id": "2", "target": "summarizer", "task": "summarize findings now"},
            ctx,
        )
        assert second.is_error
        assert "already attempted" in second.content[0].text
        assert ctx.extras["pending_handoff"]["target"] == "reviewer"

    @pytest.mark.asyncio
    async def test_format_failure_does_not_set_seen_flag(self, tmp_path: Path) -> None:
        registry = _FakeRegistry([_manifest("reviewer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("coder"),
            },
        )
        first = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "x"}, ctx
        )
        assert first.is_error
        assert "handoff_request_seen" not in ctx.extras

        second = await _tool().execute(
            {"_call_id": "2", "target": "reviewer", "task": "review the diff for security"},
            ctx,
        )
        assert not second.is_error
        assert ctx.extras["pending_handoff"]["target"] == "reviewer"


class TestAbortAndTimeout:
    @pytest.mark.asyncio
    async def test_abort_discards_metadata(self, tmp_path: Path) -> None:
        registry = _FakeRegistry([_manifest("reviewer")])
        abort = asyncio.Event()
        abort.set()
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("coder"),
            },
            abort=abort,
        )
        result = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "review the diff for security"},
            ctx,
        )
        assert result.is_error
        assert "discarded" in result.content[0].text
        assert "pending_handoff" not in ctx.extras

    @pytest.mark.asyncio
    async def test_timeout_discards_metadata(self, tmp_path: Path) -> None:
        registry = _FakeRegistry([_manifest("reviewer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("coder"),
                "subagent_timed_out": True,
            },
        )
        result = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "review the diff for security"},
            ctx,
        )
        assert result.is_error
        assert "discarded" in result.content[0].text
        assert "pending_handoff" not in ctx.extras


class TestPendingHandoffMetadata:
    @pytest.mark.asyncio
    async def test_chain_origin_generates_fresh_chain_id(
        self, tmp_path: Path
    ) -> None:
        registry = _FakeRegistry([_manifest("reviewer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("coder"),
            },
        )
        result = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "review the diff for security"},
            ctx,
        )
        assert not result.is_error
        ph = ctx.extras["pending_handoff"]
        assert ph["target"] == "reviewer"
        assert ph["task"] == "review the diff for security"
        assert ph["source_subagent"] == "coder"
        assert ph["source_sub_session_id"] == "ses_main#sub:abc123def456"
        assert isinstance(ph["source_chain_id"], str)
        assert len(ph["source_chain_id"]) == 32
        assert ph["source_hop_index"] == 0
        assert ph["source_effective_hop_index"] == 0

    @pytest.mark.asyncio
    async def test_mid_chain_inherits_chain_id_and_hops(
        self, tmp_path: Path
    ) -> None:
        registry = _FakeRegistry([_manifest("reviewer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("reviewer"),
                "handoff_chain_id": "abc123",
                "handoff_hop_index": 2,
                "effective_hop_index": 3,
            },
        )
        result = await _tool().execute(
            {
                "_call_id": "1",
                "target": "reviewer",
                "task": "another review pass please",
            },
            ctx,
        )
        assert not result.is_error
        ph = ctx.extras["pending_handoff"]
        assert ph["source_chain_id"] == "abc123"
        assert ph["source_hop_index"] == 2
        assert ph["source_effective_hop_index"] == 3

    @pytest.mark.asyncio
    async def test_effective_hop_index_missing_falls_back_to_hop_index(
        self, tmp_path: Path
    ) -> None:
        registry = _FakeRegistry([_manifest("reviewer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("reviewer"),
                "handoff_chain_id": "abc123",
                "handoff_hop_index": 4,
            },
        )
        result = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "review the diff for security"},
            ctx,
        )
        assert not result.is_error
        ph = ctx.extras["pending_handoff"]
        assert ph["source_hop_index"] == 4
        assert ph["source_effective_hop_index"] == 4

    @pytest.mark.asyncio
    async def test_should_break_after_results_set(
        self, tmp_path: Path
    ) -> None:
        registry = _FakeRegistry([_manifest("reviewer")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_registry": registry,
                "subagent_manifest": _manifest("coder"),
            },
        )
        result = await _tool().execute(
            {"_call_id": "1", "target": "reviewer", "task": "review the diff for security"},
            ctx,
        )
        assert not result.is_error
        assert ctx.extras["should_break_after_results"] is True
        assert "Handoff to reviewer queued" in result.content[0].text
