"""注入面：身份、技能提供者、附加工具。

每条断言都看实际产物——最终提示词文本、真实工具返回值、注册表内容——
而不是"参数被接受了"。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from zeyi.core.agent.factory import create_agent_runner_deps
from zeyi.core.agent.tools.registry import ToolContext, ToolRegistry, text_result
from zeyi.infra.settings import Settings
from zeyi.storage.session.base import InMemorySessionStore

DEFAULT_IDENTITY = "You are Zeyi, a multi-channel AI assistant with tool access."
IDENTITY_CN = "你是 OpenSteward，一个会记住用户的个人助理。"
MODEL = "deepseek/deepseek-v4-pro"


def _ctx() -> ToolContext:
    return ToolContext(workspace_id="default", workspace_path=Path("/tmp"), session_id="s1")


def _settings(progressive: bool = True) -> Settings:
    settings = Settings()
    settings.skills.progressive_disclosure = progressive
    return settings


async def _deps(progressive: bool = True, **kwargs: Any) -> Any:
    return await create_agent_runner_deps(
        _settings(progressive), InMemorySessionStore(), **kwargs
    )


def _prompt(deps: Any, **overrides: Any) -> str:
    from zeyi.core.agent.system_prompt import PromptInputs, build_frozen_prefix

    kwargs: dict[str, Any] = {
        "session_id": "web:me",
        "workspace_id": "me",
        "agent_id": "default",
        "model": MODEL,
    }
    if deps.persona:
        kwargs["identity"] = deps.persona.core
        kwargs["persona_appendix"] = deps.persona.appendix
    kwargs.update(overrides)
    return build_frozen_prefix(PromptInputs(**kwargs)).text


class _RichProvider:
    index = "<available_skills><skill><name>alpha</name></skill></available_skills>"

    def resolve_skills_prompt(self, workspace_path: str) -> str | None:
        return self.index

    def get_skill_detail(self, name: str) -> str | None:
        return "# Alpha body" if name == "alpha" else None


class _NoDetailProvider:
    def resolve_skills_prompt(self, workspace_path: str) -> str | None:
        return None


class _RaisingProvider:
    def __init__(self) -> None:
        self.calls = 0

    def resolve_skills_prompt(self, workspace_path: str) -> str | None:
        self.calls += 1
        raise RuntimeError("index exploded")

    def get_skill_detail(self, name: str) -> str | None:
        return None


class _BlankBodyProvider:
    def resolve_skills_prompt(self, workspace_path: str) -> str | None:
        return None

    def get_skill_detail(self, name: str) -> str | None:
        return "   "


class _ProbeTool:
    name = "probe_store_tool"
    description = "Probe that reports the memory store it was built with."
    parameters: dict[str, Any] = {"type": "object", "properties": {}}
    side_effect = False
    tool_class = "read"

    def __init__(self, store: Any) -> None:
        self._store = store

    async def execute(self, args: dict[str, Any], context: ToolContext) -> Any:
        return text_result(args.get("_call_id", ""), type(self._store).__name__)


class _FakeStore:
    async def close(self) -> None:
        return None


class TestIdentityInjection:
    async def test_injected_persona_core_reaches_prompt(self) -> None:
        from zeyi.core.agent.system_prompt import PersonaParts

        deps = await _deps(persona=PersonaParts(core=IDENTITY_CN, appendix="写作细则"))
        text = _prompt(deps)

        assert IDENTITY_CN in text
        assert DEFAULT_IDENTITY not in text

    async def test_injected_appendix_also_reaches_prompt(self) -> None:
        from zeyi.core.agent.system_prompt import PersonaParts

        deps = await _deps(persona=PersonaParts(core=IDENTITY_CN, appendix="细则甲乙丙"))
        assert "细则甲乙丙" in _prompt(deps)

    async def test_no_injection_falls_back_to_engine_default(self) -> None:
        deps = await _deps()

        assert deps.persona is None
        assert DEFAULT_IDENTITY in _prompt(deps)

    def test_runner_reads_core_and_appendix_from_persona(self) -> None:
        import inspect

        from zeyi.core.agent import runner as runner_module

        source = inspect.getsource(runner_module)
        args = source[source.find("prompt_inputs = PromptInputs(") :][:1200]
        assert "deps.persona.core" in args, "runner 没有从 persona 取核心段"
        assert "deps.persona.appendix" in args, "runner 没有从 persona 取附录段"


class TestSkillProviderInjection:
    async def test_injected_provider_replaces_default(self) -> None:
        provider = _RichProvider()
        deps = await _deps(skill_provider=provider)

        assert deps.skill_provider is provider

    async def test_skill_view_binds_injected_provider(self) -> None:
        deps = await _deps(skill_provider=_RichProvider())

        tool = deps.tools.get("skill_view")
        assert tool is not None
        result = await tool.execute({"_call_id": "c1", "name": "alpha"}, _ctx())
        assert not result.is_error
        assert result.content[0].text == "# Alpha body"

    async def test_blank_body_is_not_reported_as_missing(self) -> None:
        from zeyi.core.agent.tools.skill_view import SkillViewTool

        result = await SkillViewTool(_BlankBodyProvider()).execute(
            {"_call_id": "c1", "name": "blank"}, _ctx()
        )

        text = result.content[0].text
        assert "not found" not in text.lower(), f"空正文被报成了不存在: {text}"
        assert result.is_error is False

    async def test_provider_without_get_skill_detail_fails_at_startup(self) -> None:
        with pytest.raises(TypeError) as exc:
            await _deps(skill_provider=_NoDetailProvider())
        assert "get_skill_detail" in str(exc.value)

    async def test_missing_method_fails_even_when_disclosure_off(self) -> None:
        with pytest.raises(TypeError) as exc:
            await _deps(progressive=False, skill_provider=_NoDetailProvider())
        assert "get_skill_detail" in str(exc.value), "缺方法校验不应受渐进披露开关影响"

    async def test_raising_provider_degrades_to_no_skills_prompt(self) -> None:
        from zeyi.core.agent.runner import _resolve_skills_prompt

        provider = _RaisingProvider()
        deps = await _deps(skill_provider=provider)

        assert _resolve_skills_prompt(deps, "/tmp") is None
        assert provider.calls == 1


class TestToolRegistrar:
    async def test_registrar_receives_deps_and_memory_store(self) -> None:
        seen: dict[str, Any] = {}
        store = _FakeStore()

        def registrar(tools: ToolRegistry, deps: Any) -> None:
            seen["deps"] = deps
            seen["store"] = deps.memory_store
            tools.register(_ProbeTool(deps.memory_store))

        deps = await _deps(tool_registrar=registrar, memory_store=store)

        assert seen["deps"] is deps
        assert seen["store"] is store
        assert "probe_store_tool" in deps.tools

    async def test_registered_tool_appears_in_prompt(self) -> None:
        def registrar(tools: ToolRegistry, deps: Any) -> None:
            tools.register(_ProbeTool(object()))

        deps = await _deps(tool_registrar=registrar)
        summaries = [
            (t.name, t.description) for t in (deps.tools.get(n) for n in deps.tools.names()) if t
        ]

        assert "probe_store_tool" in _prompt(deps, tools=summaries)

    async def test_duplicate_name_fails_and_names_the_conflict(self) -> None:
        def registrar(tools: ToolRegistry, deps: Any) -> None:
            tools.register(_ProbeTool(object()))
            tools.register(_ProbeTool(object()))

        with pytest.raises(ValueError) as exc:
            await _deps(tool_registrar=registrar)
        assert "probe_store_tool" in str(exc.value)

    async def test_one_invalid_tool_aborts_whole_registration(self) -> None:
        class _NoClassTool:
            name = "bad_tool"
            description = "bad"
            parameters: dict[str, Any] = {"type": "object", "properties": {}}
            side_effect = False

            async def execute(self, args: dict[str, Any], context: ToolContext) -> Any:
                raise NotImplementedError

        def registrar(tools: ToolRegistry, deps: Any) -> None:
            tools.register(_ProbeTool(object()))
            tools.register(_NoClassTool())

        with pytest.raises(ValueError):
            await _deps(tool_registrar=registrar)

    def test_product_registrar_is_idempotent(self) -> None:
        from opensteward.tools import register_product_tools

        tools = ToolRegistry()
        deps = type("D", (), {"memory_store": _FakeStore(), "session_store": None, "settings": None})()

        register_product_tools(tools, deps)
        once = set(tools.names())
        register_product_tools(tools, deps)

        assert set(tools.names()) == once


class TestToolSurfaceConsistency:
    async def test_every_registered_tool_reaches_the_prompt(self) -> None:
        deps = await _deps()
        names = sorted(deps.tools.names())
        summaries = [(t.name, t.description) for t in (deps.tools.get(n) for n in names) if t]

        text = _prompt(deps, tools=summaries)
        for name in names:
            assert f"`{name}`" in text, f"工具 {name} 在注册表里但没进提示词"
