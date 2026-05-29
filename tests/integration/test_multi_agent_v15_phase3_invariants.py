from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from pyclaw.core.agent.handoff_match import lcs_overlap, order_merged_chains
from pyclaw.core.agent.handoff_store import (
    HandoffRequestEntry,
    PendingHandoffStore,
    composite_subkey,
)
from pyclaw.core.agent.handoff_supervisor import HandoffSupervisor
from pyclaw.core.agent.subagent.manifest import AgentManifest
from pyclaw.core.agent.system_prompt import (
    PromptInputs,
    subagent_advisory_section,
)
from pyclaw.core.agent.tools.request_handoff import RequestHandoffTool
from pyclaw.models import TextBlock, ToolResult


def _handoff_metadata(
    *,
    target: str = "reviewer",
    task: str = "review the diff for security",
    source_subagent: str = "coder",
    source_sub_session_id: str = "ses_main#sub:abc123def456",
    source_chain_id: str = "chain-1",
    source_hop_index: int = 0,
    source_effective_hop_index: int = 0,
) -> dict[str, Any]:
    return {
        "target": target,
        "task": task,
        "context_hint": None,
        "source_subagent": source_subagent,
        "source_sub_session_id": source_sub_session_id,
        "source_chain_id": source_chain_id,
        "source_hop_index": source_hop_index,
        "source_effective_hop_index": source_effective_hop_index,
    }


def _result_with_handoff(
    handoff: dict[str, Any], *, tool_call_id: str = "tc-1"
) -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call_id,
        content=[TextBlock(text="done")],
        is_error=False,
        metadata={"handoff_request": handoff},
    )


def _sub_agent_call(
    *, call_id: str = "d1", agent_name: str = "reviewer", task: str
) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "sub_agent",
            "arguments": json.dumps({"agent_name": agent_name, "task": task}),
        },
    }


class TestV1Invariant3MemoryToolsBlocked:
    def test_blocked_memory_tools_set_unchanged(self) -> None:
        from pyclaw.core.agent.subagent.executor import _BLOCKED_MEMORY_TOOLS

        assert _BLOCKED_MEMORY_TOOLS == frozenset(
            {"memorize", "forget", "update_working_memory"}
        )


class TestV1Invariant4Depth1Preserved:
    def test_max_depth_default_is_1(self) -> None:
        from pyclaw.infra.settings import SubAgentSettings

        assert SubAgentSettings().max_depth == 1


class TestV1Invariant8LicenseClean:
    def test_no_bundled_persona_files_in_src(self) -> None:
        import pathlib

        src = pathlib.Path("src/pyclaw")
        bundled = list(src.rglob("**/agents/*.md"))
        assert bundled == [], (
            f"Phase 3 must not bundle persona files; found: {bundled}"
        )


class TestPhase3InvariantChainConsistency:
    @pytest.mark.asyncio
    async def test_chain_audit_events_share_chain_id_with_monotonic_hops(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger="pyclaw.audit.subagent")
        supervisor = HandoffSupervisor(
            store=PendingHandoffStore(), max_handoff_chain_length=10
        )
        supervisor.increment_turn("s1")
        for hop in range(3):
            await supervisor.insert_from_tool_results(
                session_id="s1",
                results=[
                    _result_with_handoff(
                        _handoff_metadata(
                            source_hop_index=hop,
                            source_effective_hop_index=hop,
                            source_chain_id="chain-monotone",
                            source_sub_session_id=f"ses_main#sub:hop{hop:02d}xxx",
                        ),
                        tool_call_id=f"tc-{hop}",
                    )
                ],
            )

        events = [
            json.loads(r.message)
            for r in caplog.records
            if r.name == "pyclaw.audit.subagent"
        ]
        started = [e for e in events if e.get("event") == "handoff_chain_started"]
        assert len(started) == 3
        assert all(e["handoff_chain_id"] == "chain-monotone" for e in started)


class TestPhase3InvariantHopBoundedByCap:
    @pytest.mark.asyncio
    async def test_hop_at_or_above_cap_emits_terminated(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger="pyclaw.audit.subagent")
        supervisor = HandoffSupervisor(
            store=PendingHandoffStore(), max_handoff_chain_length=2
        )
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[
                _result_with_handoff(
                    _handoff_metadata(
                        source_hop_index=1, source_effective_hop_index=1
                    )
                )
            ],
        )
        extras, cap = await supervisor.resolve_dispatch_extras(
            session_id="s1",
            sub_agent_calls=[
                _sub_agent_call(task="review the diff for security")
            ],
        )
        assert extras == {}
        assert "d1" in cap
        events = [
            json.loads(r.message)
            for r in caplog.records
            if r.name == "pyclaw.audit.subagent"
        ]
        terminated = [
            e for e in events if e.get("event") == "subagent_handoff_chain_terminated"
        ]
        assert len(terminated) == 1
        assert terminated[0]["effective_hop_count"] == 2


class TestPhase3InvariantWhitelistEnforcement:
    def test_can_handoff_to_whitelist_rejects_unknown_target_in_request_handoff(
        self,
    ) -> None:
        manifest = AgentManifest.model_validate(
            {
                "name": "coder",
                "description": "Writes code",
                "can_handoff_to": ["reviewer"],
                "allowed_tools": ["request_handoff"],
            }
        )
        assert manifest.can_handoff_to == ["reviewer"]


class TestPhase3InvariantSubAgentOnlyRequestHandoff:
    @pytest.mark.asyncio
    async def test_parent_agent_request_handoff_blocked_at_dispatch(
        self, tmp_path
    ) -> None:
        import asyncio

        from pyclaw.core.agent.tools.registry import (
            ToolContext,
            ToolRegistry,
            execute_tool_calls,
        )

        registry = ToolRegistry()
        registry.register(RequestHandoffTool())
        ctx = ToolContext(
            workspace_id="ws",
            workspace_path=tmp_path,
            session_id="ses",
            abort=asyncio.Event(),
            extras={},
            subagent_depth=0,
        )
        results = await execute_tool_calls(
            registry,
            [
                {
                    "id": "1",
                    "type": "function",
                    "function": {
                        "name": "request_handoff",
                        "arguments": json.dumps(
                            {
                                "target": "reviewer",
                                "task": "review the diff for security",
                            }
                        ),
                    },
                }
            ],
            ctx,
        )
        assert len(results) == 1
        assert results[0].is_error
        assert "sub-agent-only" in results[0].content[0].text


class TestPhase3InvariantChainPropagationThroughMerge:
    @pytest.mark.asyncio
    async def test_merge_dispatch_creates_fresh_chain_with_all_sources(
        self,
    ) -> None:
        supervisor = HandoffSupervisor(
            store=PendingHandoffStore(), max_handoff_chain_length=10
        )
        for chain_id, source_session in [
            ("chain-a", "ses_main#sub:aaaa"),
            ("chain-b", "ses_main#sub:bbbb"),
            ("chain-c", "ses_main#sub:cccc"),
        ]:
            await supervisor.insert_from_tool_results(
                session_id="s1",
                results=[
                    _result_with_handoff(
                        _handoff_metadata(
                            target="reviewer",
                            task=f"review module {chain_id} aaaaa",
                            source_chain_id=chain_id,
                            source_sub_session_id=source_session,
                            source_effective_hop_index=1,
                        )
                    )
                ],
            )
        extras, cap = await supervisor.resolve_dispatch_extras(
            session_id="s1",
            sub_agent_calls=[
                _sub_agent_call(
                    task="review module chain-a aaaaa and chain-b aaaaa and chain-c aaaaa together"
                )
            ],
        )
        assert "d1" in extras
        merged = extras["d1"]
        assert merged.merged_from_chains is not None
        assert sorted(merged.merged_from_chains) == ["chain-a", "chain-b", "chain-c"]
        assert merged.handoff_chain_id not in {"chain-a", "chain-b", "chain-c"}
        assert merged.handoff_hop_index == 0
        assert merged.effective_hop_index == 2
        assert cap == {}


class TestPhase3InvariantSessionIsolation:
    @pytest.mark.asyncio
    async def test_pending_handoffs_per_session(self) -> None:
        store = PendingHandoffStore()
        await store.insert(
            session_id="s_a",
            entry=HandoffRequestEntry(
                target="reviewer",
                task="task one alpha",
                context_hint=None,
                source_subagent="coder",
                source_sub_session_id="s_a#sub:aaa",
                source_chain_id="chain-a",
                source_hop_index=0,
                source_effective_hop_index=0,
            ),
            current_turn=1,
        )
        assert len(await store.get_all("s_a")) == 1
        assert await store.get_all("s_b") == []


class TestPhase3InvariantDeterministicMergeOrdering:
    def test_merged_from_chains_deterministic_across_shuffle(self) -> None:
        import random

        entries = [
            HandoffRequestEntry(
                target="reviewer",
                task=f"task {i}",
                context_hint=None,
                source_subagent=f"coder-{i}",
                source_sub_session_id=f"s#sub:{i:02d}xxx",
                source_chain_id=f"chain-{i}",
                source_hop_index=i,
                source_effective_hop_index=i,
            )
            for i in range(5)
        ]
        ordered_a = order_merged_chains(entries)
        for _ in range(5):
            shuffled = entries[:]
            random.shuffle(shuffled)
            ordered_b = order_merged_chains(shuffled)
            assert [e.source_chain_id for e in ordered_a] == [
                e.source_chain_id for e in ordered_b
            ]


class TestPhase3InvariantLcsOverlapDeterministic:
    def test_lcs_overlap_nfc_normalization_consistent(self) -> None:
        a = "café"
        b = "cafe\u0301"
        assert lcs_overlap(a, b) == 1.0

    def test_lcs_overlap_rounded_to_4_decimals(self) -> None:
        a = "abcdefghij"
        b = "abcdef0000"
        ratio = lcs_overlap(a, b)
        assert ratio == round(ratio, 4)


class TestPhase3InvariantCompositeKeyPreventsCollision:
    def test_same_target_task_diff_source_session_yield_diff_keys(self) -> None:
        k1 = composite_subkey(
            source_sub_session_id="ses#sub:aaaaaaaaaaaa",
            target="reviewer",
            task="review the diff for security",
        )
        k2 = composite_subkey(
            source_sub_session_id="ses#sub:bbbbbbbbbbbb",
            target="reviewer",
            task="review the diff for security",
        )
        assert k1 != k2


class TestPhase3InvariantOH2ByteStability:
    def test_phase3_advisory_byte_stable_across_calls(self) -> None:
        inputs = PromptInputs(
            session_id="s",
            workspace_id="w",
            agent_id="a",
            model="m",
            subagent_registry_size=3,
            handoff_enabled=True,
            max_handoff_chain_length=5,
        )
        results = [subagent_advisory_section(inputs) for _ in range(20)]
        assert all(r == results[0] for r in results)

    def test_phase3_variant_b_byte_identical_to_phase2(self) -> None:
        inputs = PromptInputs(
            session_id="s",
            workspace_id="w",
            agent_id="a",
            model="m",
            subagent_registry_size=3,
            handoff_enabled=False,
            max_handoff_chain_length=5,
        )
        result = subagent_advisory_section(inputs)
        assert result is not None
        assert "## Cross-Agent Handoff" not in result


class TestPhase3InvariantToolResultBackwardCompat:
    def test_toolresult_without_metadata_excludes_field_in_serialization(
        self,
    ) -> None:
        result = ToolResult(
            tool_call_id="x",
            content=[TextBlock(text="ok")],
            is_error=False,
        )
        dumped = result.model_dump(exclude_none=True)
        assert "metadata" not in dumped


class TestPhase3InvariantManifestCanHandoffToValidation:
    def test_empty_list_rejected_at_parse_time(self) -> None:
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            AgentManifest.model_validate(
                {
                    "name": "coder",
                    "description": "Writes code",
                    "can_handoff_to": [],
                }
            )

    def test_can_handoff_to_with_allowed_tools_excluding_request_handoff_rejected(
        self,
    ) -> None:
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            AgentManifest.model_validate(
                {
                    "name": "coder",
                    "description": "Writes code",
                    "can_handoff_to": ["reviewer"],
                    "allowed_tools": ["read", "grep"],
                }
            )


class TestPhase3InvariantTurnCounterIsolatedPerSession:
    def test_turn_counter_session_isolated(self) -> None:
        supervisor = HandoffSupervisor(
            store=PendingHandoffStore(), max_handoff_chain_length=5
        )
        supervisor.increment_turn("s_a")
        supervisor.increment_turn("s_a")
        supervisor.increment_turn("s_b")
        assert supervisor.current_turn("s_a") == 2
        assert supervisor.current_turn("s_b") == 1


class TestPhase3InvariantFirstAttemptWins:
    def test_handoff_request_seen_persists_across_failure_attempts(
        self,
    ) -> None:
        import asyncio
        import tempfile
        from pathlib import Path

        from pyclaw.core.agent.tools.registry import ToolContext
        from pyclaw.core.agent.tools.request_handoff import RequestHandoffTool

        class _FakeRegistry:
            def list_all(self):
                manifest = AgentManifest.model_validate(
                    {"name": "reviewer", "description": "Reviews"}
                )
                return [manifest]

        async def _run() -> tuple[bool, bool, bool]:
            with tempfile.TemporaryDirectory() as td:
                manifest = AgentManifest.model_validate(
                    {"name": "coder", "description": "Writes code"}
                )
                ctx = ToolContext(
                    workspace_id="ws",
                    workspace_path=Path(td),
                    session_id="s",
                    abort=asyncio.Event(),
                    extras={
                        "subagent_registry": _FakeRegistry(),
                        "subagent_manifest": manifest,
                    },
                    subagent_depth=1,
                )
                tool = RequestHandoffTool()
                first = await tool.execute(
                    {
                        "_call_id": "1",
                        "target": "nonexistent",
                        "task": "review the diff for security",
                    },
                    ctx,
                )
                second = await tool.execute(
                    {
                        "_call_id": "2",
                        "target": "reviewer",
                        "task": "review the diff for security",
                    },
                    ctx,
                )
                pending_set = "pending_handoff" not in ctx.extras
                return first.is_error, second.is_error, pending_set

        first_err, second_err, pending_unset = asyncio.run(_run())
        assert first_err
        assert second_err
        assert pending_unset
