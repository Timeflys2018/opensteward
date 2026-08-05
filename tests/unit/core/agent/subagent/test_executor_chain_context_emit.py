from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from unione.core.agent.subagent import AgentManifest
from unione.core.agent.subagent.executor import SubAgentExecutor
from unione.core.agent.tools.registry import ToolContext, ToolRegistry
from unione.infra.settings import SubAgentSettings
from unione.models.agent import SubagentProgressBatch, SubagentProgressItem


@dataclass
class _StubLLMResponse:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: object = field(default=None)


class _ScriptedLLM:
    default_model = "anthropic/claude-opus-4-7"

    def __init__(self, responses: list[_StubLLMResponse]) -> None:
        self._responses = list(responses)

    async def complete(self, **kwargs: Any) -> _StubLLMResponse:
        if not self._responses:
            return _StubLLMResponse(text="(no more)")
        return self._responses.pop(0)


class _CapturingEmitter:
    def __init__(self) -> None:
        self.items: list[SubagentProgressItem] = []

    def update(self, item: SubagentProgressItem) -> None:
        self.items.append(item)


def _ctx(
    tmp_path: Path, *, extras: dict | None = None
) -> ToolContext:
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras=dict(extras or {}),
        sandbox_policy=object(),
        subagent_depth=0,
    )


def _executor(tools: ToolRegistry, llm: _ScriptedLLM) -> SubAgentExecutor:
    return SubAgentExecutor(
        tool_registry=tools,
        settings=SubAgentSettings(),
        llm_client=llm,
        memory_store=None,
    )


def _manifest() -> AgentManifest:
    return AgentManifest.model_validate(
        {"name": "reviewer", "description": "Reviews code"}
    )


class TestExecutorEmitsChainContextInProgress:
    @pytest.mark.asyncio
    async def test_chain_id_and_from_subagent_propagated_to_progress_item(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        emitter = _CapturingEmitter()
        llm = _ScriptedLLM([_StubLLMResponse(text="all done")])
        ctx = _ctx(
            tmp_path,
            extras={
                "subagent_progress_emitter": emitter,
                "handoff_chain_id": "chain-xyz",
                "handoff_hop_index": 1,
                "effective_hop_index": 1,
                "pending_handoff_source_subagent": "coder",
            },
        )
        await _executor(tools, llm).run(
            _manifest(), "review please", ctx, call_id="x"
        )
        assert emitter.items, "executor should have emitted at least one item"
        for item in emitter.items:
            assert item.handoff_chain_id == "chain-xyz"
            assert item.from_subagent == "coder"

    @pytest.mark.asyncio
    async def test_no_chain_context_yields_none_fields(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        emitter = _CapturingEmitter()
        llm = _ScriptedLLM([_StubLLMResponse(text="all done")])
        ctx = _ctx(tmp_path, extras={"subagent_progress_emitter": emitter})
        await _executor(tools, llm).run(
            _manifest(), "fresh task", ctx, call_id="x"
        )
        assert emitter.items
        for item in emitter.items:
            assert item.handoff_chain_id is None
            assert item.from_subagent is None
