from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from unione.core.agent.handoff_store import (
    HandoffRequestEntry,
    PendingHandoffStore,
)
from unione.core.agent.handoff_supervisor import (
    HandoffDispatchExtras,
    HandoffSupervisor,
)
from unione.models import TextBlock, ToolResult


def _handoff_metadata(
    *,
    target: str = "reviewer",
    task: str = "review the diff for security",
    source_subagent: str = "coder",
    source_sub_session_id: str = "ses_main#sub:abc123def456",
    source_chain_id: str = "chain-1",
    source_hop_index: int = 0,
    source_effective_hop_index: int = 0,
    context_hint: str | None = None,
) -> dict[str, Any]:
    return {
        "target": target,
        "task": task,
        "context_hint": context_hint,
        "source_subagent": source_subagent,
        "source_sub_session_id": source_sub_session_id,
        "source_chain_id": source_chain_id,
        "source_hop_index": source_hop_index,
        "source_effective_hop_index": source_effective_hop_index,
    }


def _tool_result_with_handoff(
    *,
    tool_call_id: str = "tc-1",
    handoff: dict[str, Any] | None = None,
) -> ToolResult:
    metadata = {"handoff_request": handoff} if handoff is not None else None
    return ToolResult(
        tool_call_id=tool_call_id,
        content=[TextBlock(text="sub-agent done")],
        is_error=False,
        metadata=metadata,
    )


def _sub_agent_call(
    *, call_id: str = "c1", agent_name: str = "reviewer", task: str = "review"
) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "sub_agent",
            "arguments": json.dumps({"agent_name": agent_name, "task": task}),
        },
    }


@pytest.fixture
def supervisor() -> HandoffSupervisor:
    store = PendingHandoffStore()
    return HandoffSupervisor(store=store)


class TestInsertFromToolResults:
    @pytest.mark.asyncio
    async def test_inserts_entry_when_metadata_present(
        self, supervisor: HandoffSupervisor
    ) -> None:
        results = [_tool_result_with_handoff(handoff=_handoff_metadata())]
        n = await supervisor.insert_from_tool_results(
            session_id="s1", results=results
        )
        assert n == 1
        entries = await supervisor.store.get_all("s1")
        assert len(entries) == 1
        assert entries[0].target == "reviewer"

    @pytest.mark.asyncio
    async def test_skips_results_without_metadata(
        self, supervisor: HandoffSupervisor
    ) -> None:
        results = [
            ToolResult(
                tool_call_id="x",
                content=[TextBlock(text="ok")],
                is_error=False,
            ),
            _tool_result_with_handoff(handoff=_handoff_metadata()),
        ]
        n = await supervisor.insert_from_tool_results(
            session_id="s1", results=results
        )
        assert n == 1

    @pytest.mark.asyncio
    async def test_skips_metadata_without_handoff_request_key(
        self, supervisor: HandoffSupervisor
    ) -> None:
        results = [
            ToolResult(
                tool_call_id="x",
                content=[TextBlock(text="ok")],
                metadata={"unrelated": "data"},
            ),
        ]
        n = await supervisor.insert_from_tool_results(
            session_id="s1", results=results
        )
        assert n == 0
        assert await supervisor.store.get_all("s1") == []

    @pytest.mark.asyncio
    async def test_emits_handoff_chain_started_event(
        self, supervisor: HandoffSupervisor, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger="unione.audit.subagent")
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[_tool_result_with_handoff(handoff=_handoff_metadata())],
        )
        events = [
            json.loads(r.message)
            for r in caplog.records
            if r.name == "unione.audit.subagent"
        ]
        assert any(e.get("event") == "handoff_chain_started" for e in events)
        started = next(e for e in events if e.get("event") == "handoff_chain_started")
        assert started["handoff_chain_id"] == "chain-1"
        assert started["origin_subagent_name"] == "coder"
        assert started["session_id"] == "s1"


class TestResolveDispatchExtrasSingleMatch:
    @pytest.mark.asyncio
    async def test_no_pending_returns_empty(
        self, supervisor: HandoffSupervisor
    ) -> None:
        result, _ = await supervisor.resolve_dispatch_extras(
            session_id="s1",
            sub_agent_calls=[_sub_agent_call()],
        )
        assert result == {}

    @pytest.mark.asyncio
    async def test_exact_match_consumes_and_returns_extras(
        self, supervisor: HandoffSupervisor
    ) -> None:
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[
                _tool_result_with_handoff(
                    handoff=_handoff_metadata(
                        target="reviewer",
                        task="review the diff for security",
                        source_chain_id="abc-123",
                        source_hop_index=0,
                        source_effective_hop_index=0,
                    )
                )
            ],
        )
        call = _sub_agent_call(
            call_id="dispatch-1",
            agent_name="reviewer",
            task="review the diff for security",
        )
        extras, _ = await supervisor.resolve_dispatch_extras(
            session_id="s1", sub_agent_calls=[call]
        )
        assert "dispatch-1" in extras
        assert extras["dispatch-1"].handoff_chain_id == "abc-123"
        assert extras["dispatch-1"].handoff_hop_index == 1
        assert extras["dispatch-1"].effective_hop_index == 1
        assert extras["dispatch-1"].merged_from_chains is None
        assert await supervisor.store.get_all("s1") == []

    @pytest.mark.asyncio
    async def test_unrelated_dispatch_no_match(
        self, supervisor: HandoffSupervisor
    ) -> None:
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[
                _tool_result_with_handoff(
                    handoff=_handoff_metadata(
                        task="review the diff for security"
                    )
                )
            ],
        )
        call = _sub_agent_call(
            agent_name="reviewer", task="completely different task content here"
        )
        extras, _ = await supervisor.resolve_dispatch_extras(
            session_id="s1", sub_agent_calls=[call]
        )
        assert extras == {}
        entries = await supervisor.store.get_all("s1")
        assert len(entries) == 1


class TestSessionIsolation:
    @pytest.mark.asyncio
    async def test_session_a_pending_does_not_match_session_b_dispatch(
        self, supervisor: HandoffSupervisor
    ) -> None:
        await supervisor.insert_from_tool_results(
            session_id="s_a",
            results=[
                _tool_result_with_handoff(handoff=_handoff_metadata())
            ],
        )
        call = _sub_agent_call(
            agent_name="reviewer", task="review the diff for security"
        )
        extras_b, _ = await supervisor.resolve_dispatch_extras(
            session_id="s_b", sub_agent_calls=[call]
        )
        assert extras_b == {}
        assert len(await supervisor.store.get_all("s_a")) == 1


class TestMergeDispatch:
    @pytest.mark.asyncio
    async def test_merge_creates_fresh_chain_with_merged_from_chains(
        self, supervisor: HandoffSupervisor
    ) -> None:
        for chain_id, source in [
            ("chain-a", "ses_main#sub:aaaa"),
            ("chain-b", "ses_main#sub:bbbb"),
        ]:
            await supervisor.insert_from_tool_results(
                session_id="s1",
                results=[
                    _tool_result_with_handoff(
                        handoff=_handoff_metadata(
                            target="reviewer",
                            task=f"review module {chain_id} aaaaa",
                            source_subagent="coder",
                            source_sub_session_id=source,
                            source_chain_id=chain_id,
                            source_effective_hop_index=2,
                        )
                    )
                ],
            )

        merge_call = _sub_agent_call(
            call_id="merged",
            agent_name="reviewer",
            task="review module chain-a aaaaa and module chain-b aaaaa together",
        )
        extras, _ = await supervisor.resolve_dispatch_extras(
            session_id="s1", sub_agent_calls=[merge_call]
        )
        assert "merged" in extras
        m = extras["merged"]
        assert m.handoff_hop_index == 0
        assert m.effective_hop_index == 3
        assert m.merged_from_chains is not None
        assert sorted(m.merged_from_chains) == ["chain-a", "chain-b"]
        assert m.handoff_chain_id not in {"chain-a", "chain-b"}
        assert await supervisor.store.get_all("s1") == []


class TestExpiry:
    @pytest.mark.asyncio
    async def test_expired_entries_emit_audit_event(
        self,
        supervisor: HandoffSupervisor,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.INFO, logger="unione.audit.subagent")
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[_tool_result_with_handoff(handoff=_handoff_metadata())],
        )
        for _ in range(5):
            supervisor.increment_turn("s1")
        expired = await supervisor.expire_aged(session_id="s1", ttl_turns=3)
        assert len(expired) == 1
        events = [
            json.loads(r.message)
            for r in caplog.records
            if r.name == "unione.audit.subagent"
        ]
        assert any(e.get("event") == "handoff_request_expired" for e in events)


class TestClearSession:
    @pytest.mark.asyncio
    async def test_clear_resets_turn_counter(
        self, supervisor: HandoffSupervisor
    ) -> None:
        supervisor.increment_turn("s1")
        supervisor.increment_turn("s1")
        assert supervisor.current_turn("s1") == 2

        await supervisor.clear_session("s1")
        assert supervisor.current_turn("s1") == 0


class TestNonSubAgentCallsIgnored:
    @pytest.mark.asyncio
    async def test_non_sub_agent_call_not_resolved(
        self, supervisor: HandoffSupervisor
    ) -> None:
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[_tool_result_with_handoff(handoff=_handoff_metadata())],
        )
        call = {
            "id": "x",
            "type": "function",
            "function": {
                "name": "bash",
                "arguments": json.dumps({"command": "ls"}),
            },
        }
        extras, _ = await supervisor.resolve_dispatch_extras(
            session_id="s1", sub_agent_calls=[call]
        )
        assert extras == {}
