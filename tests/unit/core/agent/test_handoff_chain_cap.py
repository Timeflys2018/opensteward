from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from pyclaw.core.agent.handoff_store import PendingHandoffStore
from pyclaw.core.agent.handoff_supervisor import (
    CapExceededInfo,
    HandoffSupervisor,
)
from pyclaw.models import TextBlock, ToolResult


def _handoff_metadata(
    *,
    target: str = "reviewer",
    task: str = "review the diff for security",
    source_subagent: str = "coder",
    source_sub_session_id: str = "ses_main#sub:abc",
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
    *, tool_call_id: str = "tc-1", handoff: dict | None = None
) -> ToolResult:
    metadata = {"handoff_request": handoff} if handoff is not None else None
    return ToolResult(
        tool_call_id=tool_call_id,
        content=[TextBlock(text="done")],
        is_error=False,
        metadata=metadata,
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


class TestCapEnforcementSingleMatch:
    @pytest.mark.asyncio
    async def test_below_cap_succeeds(self) -> None:
        store = PendingHandoffStore()
        supervisor = HandoffSupervisor(store=store, max_handoff_chain_length=5)
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[
                _result_with_handoff(
                    handoff=_handoff_metadata(
                        source_hop_index=2, source_effective_hop_index=2
                    )
                )
            ],
        )
        extras, cap_exceeded = await supervisor.resolve_dispatch_extras(
            session_id="s1",
            sub_agent_calls=[
                _sub_agent_call(
                    call_id="d1",
                    agent_name="reviewer",
                    task="review the diff for security",
                )
            ],
        )
        assert "d1" in extras
        assert extras["d1"].effective_hop_index == 3
        assert cap_exceeded == {}

    @pytest.mark.asyncio
    async def test_at_cap_rejects_and_emits_terminated_audit(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger="pyclaw.audit.subagent")
        store = PendingHandoffStore()
        supervisor = HandoffSupervisor(store=store, max_handoff_chain_length=5)
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[
                _result_with_handoff(
                    handoff=_handoff_metadata(
                        source_hop_index=4, source_effective_hop_index=4
                    )
                )
            ],
        )
        extras, cap_exceeded = await supervisor.resolve_dispatch_extras(
            session_id="s1",
            sub_agent_calls=[
                _sub_agent_call(
                    call_id="d1",
                    agent_name="reviewer",
                    task="review the diff for security",
                )
            ],
        )
        assert extras == {}
        assert "d1" in cap_exceeded
        info = cap_exceeded["d1"]
        assert info.effective_hop_count == 5
        assert info.cap == 5
        assert info.requested_target == "reviewer"

        events = [
            json.loads(r.message)
            for r in caplog.records
            if r.name == "pyclaw.audit.subagent"
        ]
        terminated = [
            e for e in events if e.get("event") == "subagent_handoff_chain_terminated"
        ]
        assert len(terminated) == 1
        assert terminated[0]["effective_hop_count"] == 5
        assert terminated[0]["cap"] == 5

    @pytest.mark.asyncio
    async def test_cap_exceeded_consumes_pending_entry(self) -> None:
        store = PendingHandoffStore()
        supervisor = HandoffSupervisor(store=store, max_handoff_chain_length=2)
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[
                _result_with_handoff(
                    handoff=_handoff_metadata(
                        source_hop_index=1, source_effective_hop_index=1
                    )
                )
            ],
        )
        await supervisor.resolve_dispatch_extras(
            session_id="s1",
            sub_agent_calls=[
                _sub_agent_call(
                    call_id="d1",
                    agent_name="reviewer",
                    task="review the diff for security",
                )
            ],
        )
        assert await store.get_all("s1") == []


class TestCapEnforcementMergeDispatch:
    @pytest.mark.asyncio
    async def test_merge_with_effective_below_cap_succeeds(self) -> None:
        store = PendingHandoffStore()
        supervisor = HandoffSupervisor(store=store, max_handoff_chain_length=5)
        for chain_id, source in [
            ("chain-a", "ses_main#sub:aaaa"),
            ("chain-b", "ses_main#sub:bbbb"),
        ]:
            await supervisor.insert_from_tool_results(
                session_id="s1",
                results=[
                    _result_with_handoff(
                        handoff=_handoff_metadata(
                            target="reviewer",
                            task=f"review module {chain_id} aaaaa",
                            source_sub_session_id=source,
                            source_chain_id=chain_id,
                            source_effective_hop_index=1,
                        )
                    )
                ],
            )
        extras, cap_exceeded = await supervisor.resolve_dispatch_extras(
            session_id="s1",
            sub_agent_calls=[
                _sub_agent_call(
                    call_id="d1",
                    agent_name="reviewer",
                    task="review module chain-a aaaaa and module chain-b aaaaa together",
                )
            ],
        )
        assert "d1" in extras
        assert extras["d1"].effective_hop_index == 2
        assert cap_exceeded == {}

    @pytest.mark.asyncio
    async def test_merge_does_not_bypass_cap_via_effective_hop_index(self) -> None:
        store = PendingHandoffStore()
        supervisor = HandoffSupervisor(store=store, max_handoff_chain_length=3)
        for chain_id, source in [
            ("chain-a", "ses_main#sub:aaaa"),
            ("chain-b", "ses_main#sub:bbbb"),
            ("chain-c", "ses_main#sub:cccc"),
            ("chain-d", "ses_main#sub:dddd"),
        ]:
            await supervisor.insert_from_tool_results(
                session_id="s1",
                results=[
                    _result_with_handoff(
                        handoff=_handoff_metadata(
                            target="reviewer",
                            task=f"review module {chain_id} aaaaa",
                            source_sub_session_id=source,
                            source_chain_id=chain_id,
                            source_effective_hop_index=2,
                        )
                    )
                ],
            )
        extras, cap_exceeded = await supervisor.resolve_dispatch_extras(
            session_id="s1",
            sub_agent_calls=[
                _sub_agent_call(
                    call_id="d1",
                    agent_name="reviewer",
                    task=(
                        "review module chain-a aaaaa and chain-b aaaaa "
                        "and chain-c aaaaa and chain-d aaaaa all together"
                    ),
                )
            ],
        )
        assert extras == {}
        assert "d1" in cap_exceeded
        assert cap_exceeded["d1"].effective_hop_count == 3
        assert cap_exceeded["d1"].cap == 3


class TestCapExceededErrorTextBuilder:
    def test_text_includes_hop_numbers_and_cap(self) -> None:
        store = PendingHandoffStore()
        supervisor = HandoffSupervisor(store=store, max_handoff_chain_length=5)
        info = CapExceededInfo(
            handoff_chain_id="chain-1",
            requested_target="reviewer",
            requested_task_preview="review",
            source_subagent="coder",
            effective_hop_count=5,
            cap=5,
        )
        text = supervisor.build_cap_exceeded_error_text(
            info, terminated_at_hop=5
        )
        assert "5" in text
        assert "max is 5" in text
        assert "Decide how to respond directly" in text


class TestCap1Behavior:
    @pytest.mark.asyncio
    async def test_cap_1_terminates_at_first_continuation(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger="pyclaw.audit.subagent")
        store = PendingHandoffStore()
        supervisor = HandoffSupervisor(store=store, max_handoff_chain_length=1)
        await supervisor.insert_from_tool_results(
            session_id="s1",
            results=[
                _result_with_handoff(
                    handoff=_handoff_metadata(
                        source_hop_index=0, source_effective_hop_index=0
                    )
                )
            ],
        )
        extras, cap_exceeded = await supervisor.resolve_dispatch_extras(
            session_id="s1",
            sub_agent_calls=[
                _sub_agent_call(
                    call_id="d1",
                    agent_name="reviewer",
                    task="review the diff for security",
                )
            ],
        )
        assert extras == {}
        assert "d1" in cap_exceeded
        assert cap_exceeded["d1"].effective_hop_count == 1
        assert cap_exceeded["d1"].cap == 1
