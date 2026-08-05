"""Tests for @tool decorator + FunctionTool + schema inference."""

from __future__ import annotations

import asyncio

import pytest

from pyclaw.tools import FunctionTool, _infer_schema, tool


class TestSchemaInference:
    def test_required_param(self) -> None:
        def fn(query: str) -> str:
            return query

        schema = _infer_schema(fn)
        assert schema["properties"]["query"]["type"] == "string"
        assert "query" in schema["required"]

    def test_optional_param_with_default(self) -> None:
        def fn(query: str, limit: int = 10) -> str:
            return query

        schema = _infer_schema(fn)
        assert "limit" in schema["properties"]
        assert "limit" not in schema["required"]
        assert schema["properties"]["limit"]["default"] == 10

    def test_type_mapping(self) -> None:
        def fn(a: str, b: int, c: float, d: bool) -> str:
            return ""

        schema = _infer_schema(fn)
        assert schema["properties"]["a"]["type"] == "string"
        assert schema["properties"]["b"]["type"] == "integer"
        assert schema["properties"]["c"]["type"] == "number"
        assert schema["properties"]["d"]["type"] == "boolean"

    def test_no_annotation_defaults_to_string(self) -> None:
        def fn(value) -> str:
            return str(value)

        schema = _infer_schema(fn)
        assert schema["properties"]["value"]["type"] == "string"

    def test_self_param_excluded(self) -> None:
        def fn(self, query: str) -> str:
            return query

        schema = _infer_schema(fn)
        assert "self" not in schema["properties"]
        assert "query" in schema["properties"]


class TestToolDecorator:
    def test_bare_decorator(self) -> None:
        @tool
        async def get_weather(city: str) -> str:
            return f"Weather in {city}"

        assert isinstance(get_weather, FunctionTool)
        assert get_weather.name == "get_weather"

    def test_decorator_with_name(self) -> None:
        @tool(name="weather_tool")
        async def get_weather(city: str) -> str:
            return city

        assert get_weather.name == "weather_tool"

    def test_decorator_with_description(self) -> None:
        @tool(description="Get current weather")
        async def get_weather(city: str) -> str:
            """Old description in docstring."""
            return city

        assert get_weather.description == "Get current weather"

    def test_description_from_docstring(self) -> None:
        @tool
        async def get_weather(city: str) -> str:
            """Get weather for a city."""
            return city

        assert "Get weather" in get_weather.description

    def test_tool_class_read(self) -> None:
        @tool
        async def read_fn(x: str) -> str:
            return x

        assert read_tool_class(read_fn) == "read"
        assert read_fn.side_effect is False

    def test_tool_class_write(self) -> None:
        @tool(tool_class="write")
        async def write_fn(x: str) -> str:
            return x

        assert write_fn.tool_class == "write"
        assert write_fn.side_effect is True


class TestFunctionToolExecution:
    async def test_async_function_execution(self) -> None:
        @tool
        async def get_weather(city: str) -> str:
            return f"Weather in {city}: sunny"

        result = await get_weather.execute({"city": "Tokyo", "_call_id": "c1"}, _mock_context())
        assert not result.is_error
        assert "Tokyo" in result.content[0].text  # type: ignore[union-attr]
        assert "sunny" in result.content[0].text  # type: ignore[union-attr]

    async def test_sync_function_execution(self) -> None:
        @tool
        def get_count() -> str:
            return "42"

        result = await get_count.execute({"_call_id": "c2"}, _mock_context())
        assert not result.is_error
        assert "42" in result.content[0].text  # type: ignore[union-attr]

    async def test_function_raises_exception(self) -> None:
        @tool
        async def failing_tool(x: str) -> str:
            raise ValueError("boom")

        result = await failing_tool.execute({"x": "test", "_call_id": "c3"}, _mock_context())
        assert result.is_error
        assert "boom" in result.content[0].text  # type: ignore[union-attr]

    async def test_extra_args_ignored(self) -> None:
        @tool
        async def echo(msg: str) -> str:
            return msg

        result = await echo.execute(
            {"msg": "hello", "extra_arg": "ignored", "_call_id": "c4"},
            _mock_context(),
        )
        assert not result.is_error
        assert "hello" in result.content[0].text  # type: ignore[union-attr]


def read_tool_class(t: FunctionTool) -> str:
    return t.tool_class


def _mock_context() -> Any:
    from pyclaw.core.agent.tools.registry import ToolContext
    from pathlib import Path

    return ToolContext(
        workspace_id="default",
        workspace_path=Path("/tmp"),
        session_id="s1",
    )


from typing import Any  # noqa: E402
