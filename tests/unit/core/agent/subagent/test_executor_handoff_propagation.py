from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from unione.core.agent.subagent import AgentManifest
from unione.core.agent.subagent.executor import SubAgentExecutor
from unione.core.agent.tools.registry import ToolContext, ToolRegistry
from unione.core.agent.tools.request_handoff import RequestHandoffTool
from unione.infra.settings import SubAgentSettings


@dataclass
class _StubLLMUsage:
    input_tokens: int = 5
    output_tokens: int = 3


@dataclass
class _StubLLMResponse:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: _StubLLMUsage = field(default_factory=_StubLLMUsage)


class _ScriptedLLM:
    default_model = "anthropic/claude-opus-4-7"

    def __init__(self, responses: list[_StubLLMResponse]) -> None:
        self._responses = list(responses)

    async def complete(self, **kwargs: Any) -> _StubLLMResponse:
        if not self._responses:
            return _StubLLMResponse(text="(no more scripted responses)")
        return self._responses.pop(0)


class _FakeRegistry:
    def __init__(self, manifests: list[AgentManifest]) -> None:
        self._manifests = manifests

    def list_all(self) -> list[AgentManifest]:
        return list(self._manifests)


def _llm_call(call_id: str, name: str, **args: Any) -> dict[str, Any]:
    import json

    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": name,
            "arguments": json.dumps(args),
        },
    }


def _ctx(tmp_path: Path, *, registry: _FakeRegistry | None = None) -> ToolContext:
    extras: dict[str, Any] = {"permission_tier": "approval"}
    if registry is not None:
        extras["subagent_registry"] = registry
    return ToolContext(
        workspace_id="ws-test",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras=extras,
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


def _coder_manifest(**overrides: Any) -> AgentManifest:
    fields = {"name": "coder", "description": "Writes code"}
    fields.update(overrides)
    return AgentManifest.model_validate(fields)


def _registry_with(*names: str) -> _FakeRegistry:
    return _FakeRegistry([
        AgentManifest.model_validate({"name": n, "description": f"agent {n}"})
        for n in names
    ])


class TestExecutorWiresPendingHandoffToMetadata:
    @pytest.mark.asyncio
    async def test_successful_handoff_attaches_metadata_to_toolresult(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        tools.register(RequestHandoffTool())
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="working...",
                    tool_calls=[
                        _llm_call(
                            "1",
                            "request_handoff",
                            target="reviewer",
                            task="review the diff for security",
                        )
                    ],
                ),
            ]
        )
        registry = _registry_with("reviewer", "coder")
        ctx = _ctx(tmp_path, registry=registry)
        manifest = _coder_manifest()

        result = await _executor(tools, llm).run(manifest, "write code", ctx, call_id="x")

        assert result.outcome == "success"
        assert result.tool_result.metadata is not None
        ph = result.tool_result.metadata["handoff_request"]
        assert ph["target"] == "reviewer"
        assert ph["task"] == "review the diff for security"
        assert ph["source_subagent"] == "coder"
        assert ph["source_chain_id"] is not None
        assert ph["source_hop_index"] == 0

    @pytest.mark.asyncio
    async def test_loop_terminates_after_handoff_does_not_call_llm_again(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        tools.register(RequestHandoffTool())
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="initial",
                    tool_calls=[
                        _llm_call(
                            "1",
                            "request_handoff",
                            target="reviewer",
                            task="review the diff for security",
                        )
                    ],
                ),
                _StubLLMResponse(text="should not be reached"),
            ]
        )
        registry = _registry_with("reviewer", "coder")
        ctx = _ctx(tmp_path, registry=registry)

        result = await _executor(tools, llm).run(
            _coder_manifest(), "write code", ctx, call_id="x"
        )

        assert result.outcome == "success"
        assert result.turns == 1
        assert result.tool_result.metadata is not None

    @pytest.mark.asyncio
    async def test_no_handoff_means_no_metadata(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        llm = _ScriptedLLM([_StubLLMResponse(text="all done")])
        ctx = _ctx(tmp_path)

        result = await _executor(tools, llm).run(
            _coder_manifest(), "write code", ctx, call_id="x"
        )

        assert result.outcome == "success"
        assert result.tool_result.metadata is None

    @pytest.mark.asyncio
    async def test_failed_handoff_does_not_propagate_metadata(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        tools.register(RequestHandoffTool())
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="trying handoff",
                    tool_calls=[
                        _llm_call(
                            "1",
                            "request_handoff",
                            target="ghost-agent",
                            task="review the diff for security",
                        )
                    ],
                ),
                _StubLLMResponse(text="giving up"),
            ]
        )
        registry = _registry_with("reviewer", "coder")
        ctx = _ctx(tmp_path, registry=registry)

        result = await _executor(tools, llm).run(
            _coder_manifest(), "write code", ctx, call_id="x"
        )

        assert result.outcome == "success"
        assert result.tool_result.metadata is None

    @pytest.mark.asyncio
    async def test_handoff_in_mixed_batch_still_terminates_loop(
        self, tmp_path: Path
    ) -> None:
        from unione.core.agent.tools.registry import text_result

        class _NoOpTool:
            name = "noop"
            description = "noop"
            parameters = {"type": "object", "properties": {}}
            side_effect = False
            tool_class = "read"

            async def execute(self, args, context):
                return text_result(args.get("_call_id", ""), "noop done")

        tools = ToolRegistry()
        tools.register(RequestHandoffTool())
        tools.register(_NoOpTool())
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="batch",
                    tool_calls=[
                        _llm_call("1", "noop"),
                        _llm_call(
                            "2",
                            "request_handoff",
                            target="reviewer",
                            task="review the diff for security",
                        ),
                    ],
                ),
            ]
        )
        registry = _registry_with("reviewer", "coder")
        ctx = _ctx(tmp_path, registry=registry)

        result = await _executor(tools, llm).run(
            _coder_manifest(), "write code", ctx, call_id="x"
        )

        assert result.outcome == "success"
        assert result.turns == 1
        assert result.tool_result.metadata is not None
        assert result.tool_result.metadata["handoff_request"]["target"] == "reviewer"


class TestSubAgentManifestInjected:
    @pytest.mark.asyncio
    async def test_manifest_available_in_sub_ctx_extras(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        tools.register(RequestHandoffTool())

        registry = _registry_with("reviewer", "coder")
        ctx = _ctx(tmp_path, registry=registry)
        manifest = _coder_manifest(can_handoff_to=["reviewer"], allowed_tools=["request_handoff"])

        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="trying",
                    tool_calls=[
                        _llm_call(
                            "1",
                            "request_handoff",
                            target="summarizer",
                            task="summarize findings now",
                        )
                    ],
                ),
                _StubLLMResponse(text="done"),
            ]
        )

        result = await _executor(tools, llm).run(
            manifest, "write code", ctx, call_id="x"
        )

        assert result.outcome == "success"
        assert result.tool_result.metadata is None


class TestExecutorAppendsHandoffMarkerToFinalText:
    @pytest.mark.asyncio
    async def test_handoff_marker_present_in_final_text_when_pending_handoff(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        tools.register(RequestHandoffTool())
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="working...",
                    tool_calls=[
                        _llm_call(
                            "1",
                            "request_handoff",
                            target="reviewer",
                            task="review the diff for security issues",
                            context_hint="focus on auth.py",
                        )
                    ],
                ),
            ]
        )
        registry = _registry_with("reviewer", "coder")
        ctx = _ctx(tmp_path, registry=registry)

        result = await _executor(tools, llm).run(
            _coder_manifest(), "write code", ctx, call_id="x"
        )

        text = result.tool_result.content[0].text
        assert "[HANDOFF_REQUEST]" in text
        assert "target: reviewer" in text
        assert "task: review the diff for security issues" in text
        assert "context_hint: focus on auth.py" in text
        assert "[/HANDOFF_REQUEST]" in text

    @pytest.mark.asyncio
    async def test_handoff_marker_omits_context_hint_when_absent(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        tools.register(RequestHandoffTool())
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="working...",
                    tool_calls=[
                        _llm_call(
                            "1",
                            "request_handoff",
                            target="reviewer",
                            task="review the diff for security",
                        )
                    ],
                ),
            ]
        )
        registry = _registry_with("reviewer", "coder")
        ctx = _ctx(tmp_path, registry=registry)

        result = await _executor(tools, llm).run(
            _coder_manifest(), "write code", ctx, call_id="x"
        )

        text = result.tool_result.content[0].text
        assert "[HANDOFF_REQUEST]" in text
        assert "context_hint:" not in text

    @pytest.mark.asyncio
    async def test_no_handoff_marker_when_no_pending_handoff(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        llm = _ScriptedLLM([_StubLLMResponse(text="all done with the work")])
        ctx = _ctx(tmp_path)

        result = await _executor(tools, llm).run(
            _coder_manifest(), "write code", ctx, call_id="x"
        )

        text = result.tool_result.content[0].text
        assert text == "all done with the work"
        assert "HANDOFF_REQUEST" not in text

    @pytest.mark.asyncio
    async def test_handoff_marker_preserves_final_text_prefix(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        tools.register(RequestHandoffTool())
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="here is my work; deferring next step",
                    tool_calls=[
                        _llm_call(
                            "1",
                            "request_handoff",
                            target="reviewer",
                            task="review the diff carefully",
                        )
                    ],
                ),
            ]
        )
        registry = _registry_with("reviewer", "coder")
        ctx = _ctx(tmp_path, registry=registry)

        result = await _executor(tools, llm).run(
            _coder_manifest(), "write code", ctx, call_id="x"
        )

        text = result.tool_result.content[0].text
        assert text.startswith("here is my work; deferring next step\n")
        assert text.endswith("[/HANDOFF_REQUEST]")
