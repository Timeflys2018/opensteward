from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from pyclaw.core.agent.subagent import AgentManifest
from pyclaw.core.agent.subagent.executor import SubAgentExecutor
from pyclaw.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    error_result,
    text_result,
)
from pyclaw.infra.settings import SubAgentSettings
from pyclaw.models import ToolResult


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
        self.call_log: list[dict[str, Any]] = []

    async def complete(self, **kwargs: Any) -> _StubLLMResponse:
        self.call_log.append(kwargs)
        if not self._responses:
            return _StubLLMResponse(text="(no more scripted responses)")
        return self._responses.pop(0)


class _CaptureTool:
    def __init__(
        self,
        name: str,
        *,
        tool_class: str = "read",
        side_effect: bool = False,
        return_text: str = "ok",
    ) -> None:
        self.name = name
        self.description = f"capture {name}"
        self.parameters = {"type": "object", "properties": {}}
        self.tool_class = tool_class
        self.side_effect = side_effect
        self._return_text = return_text
        self.invocations: list[ToolContext] = []

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        self.invocations.append(context)
        return text_result(args.get("_call_id", ""), self._return_text)


def _ctx(
    *,
    workspace_path: Path,
    session_id: str = "ses_main",
    abort: asyncio.Event | None = None,
    permission_tier: str = "approval",
    sandbox_policy: object | None = None,
    subagent_depth: int = 0,
) -> ToolContext:
    extras: dict[str, Any] = {"permission_tier": permission_tier}
    sandbox = sandbox_policy if sandbox_policy is not None else object()
    return ToolContext(
        workspace_id="ws-test",
        workspace_path=workspace_path,
        session_id=session_id,
        abort=abort or asyncio.Event(),
        extras=extras,
        sandbox_policy=sandbox,
        subagent_depth=subagent_depth,
    )


def _settings() -> SubAgentSettings:
    return SubAgentSettings()


def _build_executor(
    *,
    tools: ToolRegistry,
    llm: _ScriptedLLM,
    memory_store: object | None = None,
    settings: SubAgentSettings | None = None,
) -> SubAgentExecutor:
    return SubAgentExecutor(
        tool_registry=tools,
        settings=settings or _settings(),
        llm_client=llm,
        memory_store=memory_store,
    )


def _llm_tool_call(
    *, call_id: str, name: str, arguments: dict[str, Any] | None = None
) -> dict[str, Any]:
    import json

    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": name,
            "arguments": json.dumps(arguments or {}),
        },
    }


@pytest.mark.asyncio
class TestExecutorBasics:
    async def test_text_only_response_returns_assistant_text(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        llm = _ScriptedLLM([_StubLLMResponse(text="42 is the answer")])
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="oracle", description="x")

        result = await executor.run(
            manifest, "What is 42?", _ctx(workspace_path=tmp_path), call_id="c1"
        )

        assert result.outcome == "success"
        assert result.turns == 1
        assert "42 is the answer" in result.tool_result.content[0].text
        assert result.model_used == "anthropic/claude-opus-4-7"
        assert result.tokens_input >= 0
        assert result.tokens_output >= 0

    async def test_sub_context_inherits_sandbox_and_workspace(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        capture = _CaptureTool("read", tool_class="read")
        tools.register(capture)
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="",
                    tool_calls=[_llm_tool_call(call_id="t1", name="read")],
                ),
                _StubLLMResponse(text="done"),
            ]
        )
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="oracle", description="x")
        sandbox = object()
        parent = _ctx(workspace_path=tmp_path, sandbox_policy=sandbox)

        await executor.run(manifest, "task", parent, call_id="c1")

        assert len(capture.invocations) == 1
        sub_ctx = capture.invocations[0]
        assert sub_ctx.sandbox_policy is sandbox
        assert sub_ctx.workspace_path == tmp_path
        assert sub_ctx.subagent_depth == 1
        assert sub_ctx.session_id.startswith("ses_main#sub:")
        assert sub_ctx.abort is parent.abort

    async def test_depth_increments(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        capture = _CaptureTool("read", tool_class="read")
        tools.register(capture)
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="",
                    tool_calls=[_llm_tool_call(call_id="t1", name="read")],
                ),
                _StubLLMResponse(text="done"),
            ]
        )
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="o", description="x")
        parent = _ctx(workspace_path=tmp_path, subagent_depth=0)

        await executor.run(manifest, "t", parent, call_id="c1")

        assert capture.invocations[0].subagent_depth == 1


@pytest.mark.asyncio
class TestMemoryToolExclusion:
    async def test_memorize_call_returns_error_block(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        memorize = _CaptureTool(
            "memorize", tool_class="memory-write-safe", side_effect=True
        )
        tools.register(memorize)
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="",
                    tool_calls=[_llm_tool_call(call_id="m1", name="memorize")],
                ),
                _StubLLMResponse(text="ok"),
            ]
        )
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(
            name="o", description="x", allowed_tools=["memorize"]
        )

        await executor.run(manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1")

        assert memorize.invocations == []

    async def test_forget_and_update_working_memory_blocked(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        for tool_name, tool_class in [
            ("forget", "write"),
            ("update_working_memory", "read"),
        ]:
            tools.register(
                _CaptureTool(
                    tool_name, tool_class=tool_class, side_effect=tool_name == "forget"
                )
            )

        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="",
                    tool_calls=[
                        _llm_tool_call(call_id="t1", name="forget"),
                        _llm_tool_call(call_id="t2", name="update_working_memory"),
                    ],
                ),
                _StubLLMResponse(text="end"),
            ]
        )
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="o", description="x")

        await executor.run(manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1")

        assert tools.get("forget").invocations == []  # type: ignore[attr-defined]
        assert tools.get("update_working_memory").invocations == []  # type: ignore[attr-defined]

    async def test_memory_tools_absent_from_llm_schema(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        for n, tc, se in [
            ("memorize", "memory-write-safe", True),
            ("forget", "write", True),
            ("update_working_memory", "read", False),
            ("read", "read", False),
        ]:
            tools.register(_CaptureTool(n, tool_class=tc, side_effect=se))

        llm = _ScriptedLLM([_StubLLMResponse(text="done")])
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="o", description="x")

        await executor.run(manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1")

        sent_tools = llm.call_log[0]["tools"] or []
        names = {t["function"]["name"] for t in sent_tools}
        assert "memorize" not in names
        assert "forget" not in names
        assert "update_working_memory" not in names
        assert "read" in names


@pytest.mark.asyncio
class TestAllowedToolsWhitelist:
    async def test_non_whitelisted_call_returns_error(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        bash = _CaptureTool("bash", tool_class="write", side_effect=True)
        tools.register(bash)
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="",
                    tool_calls=[_llm_tool_call(call_id="b1", name="bash")],
                ),
                _StubLLMResponse(text="end"),
            ]
        )
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(
            name="o", description="x", allowed_tools=["read", "grep"]
        )

        await executor.run(manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1")

        assert bash.invocations == []

    async def test_whitelist_filters_llm_tool_schemas(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        for n, tc in [("bash", "write"), ("read", "read"), ("grep", "read")]:
            tools.register(
                _CaptureTool(n, tool_class=tc, side_effect=tc == "write")
            )

        llm = _ScriptedLLM([_StubLLMResponse(text="done")])
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(
            name="o", description="x", allowed_tools=["read", "grep"]
        )

        await executor.run(manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1")

        sent_tools = llm.call_log[0]["tools"] or []
        names = {t["function"]["name"] for t in sent_tools}
        assert names == {"read", "grep"}


@pytest.mark.asyncio
class TestModelRouting:
    async def test_manifest_model_wins_over_routing(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        llm = _ScriptedLLM([_StubLLMResponse(text="x")])
        settings = SubAgentSettings(
            model_routing={"oracle": "openai/gpt-4o-mini"},
        )
        executor = _build_executor(tools=tools, llm=llm, settings=settings)
        manifest = AgentManifest(
            name="oracle", description="x", model="anthropic/claude-opus-4-7"
        )

        result = await executor.run(
            manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1"
        )
        assert result.model_used == "anthropic/claude-opus-4-7"

    async def test_routing_used_when_manifest_model_unset(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        llm = _ScriptedLLM([_StubLLMResponse(text="x")])
        settings = SubAgentSettings(model_routing={"oracle": "openai/gpt-4o-mini"})
        executor = _build_executor(tools=tools, llm=llm, settings=settings)
        manifest = AgentManifest(name="oracle", description="x")

        result = await executor.run(
            manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1"
        )
        assert result.model_used == "openai/gpt-4o-mini"

    async def test_default_model_used_when_no_override(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        llm = _ScriptedLLM([_StubLLMResponse(text="x")])
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="other", description="x")

        result = await executor.run(
            manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1"
        )
        assert result.model_used == "anthropic/claude-opus-4-7"


@pytest.mark.asyncio
class TestMaxTurnsAndTimeout:
    async def test_max_turns_caps_loop(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        capture = _CaptureTool("read", tool_class="read")
        tools.register(capture)
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="",
                    tool_calls=[_llm_tool_call(call_id=f"t{i}", name="read")],
                )
                for i in range(20)
            ]
        )
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="o", description="x", max_turns=3)

        result = await executor.run(
            manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1"
        )

        assert result.outcome == "max_turns_exceeded"
        assert result.turns == 3
        assert len(capture.invocations) == 3

    async def test_timeout_returns_truncated_with_prefix(self, tmp_path: Path) -> None:
        tools = ToolRegistry()

        class _SlowLLM:
            default_model = "anthropic/claude-opus-4-7"

            async def complete(self, **kwargs: Any) -> _StubLLMResponse:
                await asyncio.sleep(2.0)
                return _StubLLMResponse(text="never reached")

        executor = SubAgentExecutor(
            tool_registry=tools,
            settings=_settings(),
            llm_client=_SlowLLM(),
        )
        manifest = AgentManifest(
            name="o", description="x", timeout_seconds=0.05
        )

        result = await executor.run(
            manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1"
        )

        assert result.outcome == "timeout"
        text = result.tool_result.content[0].text
        assert text.startswith("[Sub-agent timed out at ")


@pytest.mark.asyncio
class TestAbortPropagation:
    async def test_abort_event_shared(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        capture = _CaptureTool("read", tool_class="read")
        tools.register(capture)
        abort = asyncio.Event()
        abort.set()

        llm = _ScriptedLLM([_StubLLMResponse(text="")])
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="o", description="x")

        result = await executor.run(
            manifest,
            "t",
            _ctx(workspace_path=tmp_path, abort=abort),
            call_id="c1",
        )

        assert result.outcome == "aborted"
        assert result.turns == 0


@pytest.mark.asyncio
class TestSubAgentToolBlockedInsideLoop:
    async def test_recursive_sub_agent_call_is_blocked(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        sub = _CaptureTool("sub_agent", tool_class="write", side_effect=True)
        tools.register(sub)
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="",
                    tool_calls=[_llm_tool_call(call_id="s1", name="sub_agent")],
                ),
                _StubLLMResponse(text="end"),
            ]
        )
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="o", description="x")

        await executor.run(manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1")

        assert sub.invocations == []

    async def test_sub_agent_absent_from_schema(self, tmp_path: Path) -> None:
        tools = ToolRegistry()
        tools.register(
            _CaptureTool("sub_agent", tool_class="write", side_effect=True)
        )
        tools.register(_CaptureTool("read", tool_class="read"))
        llm = _ScriptedLLM([_StubLLMResponse(text="done")])
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="o", description="x")

        await executor.run(manifest, "t", _ctx(workspace_path=tmp_path), call_id="c1")

        sent_tools = llm.call_log[0]["tools"] or []
        names = {t["function"]["name"] for t in sent_tools}
        assert "sub_agent" not in names
        assert "read" in names


@pytest.mark.asyncio
class TestToolCallIdPropagation:
    async def test_tool_result_message_uses_llm_call_id_not_tool_internal_id(
        self, tmp_path: Path
    ) -> None:
        tools = ToolRegistry()
        capture = _CaptureTool("read", tool_class="read", return_text="contents")
        tools.register(capture)

        original_call_id = "toolu_bdrk_01ABCxyz"
        llm = _ScriptedLLM(
            [
                _StubLLMResponse(
                    text="",
                    tool_calls=[_llm_tool_call(call_id=original_call_id, name="read")],
                ),
                _StubLLMResponse(text="done"),
            ]
        )
        executor = _build_executor(tools=tools, llm=llm)
        manifest = AgentManifest(name="oracle", description="x")

        await executor.run(
            manifest, "task", _ctx(workspace_path=tmp_path), call_id="parent_c1"
        )

        second_call_messages = llm.call_log[1]["messages"]
        tool_msgs = [m for m in second_call_messages if m.get("role") == "tool"]
        assert len(tool_msgs) == 1
        assert tool_msgs[0]["tool_call_id"] == original_call_id, (
            "tool message must echo the LLM's original tool_use id "
            "(Anthropic Bedrock requires tool_use_id <-> tool_result match), "
            "NOT the tool's internal call_id which is empty by design"
        )
