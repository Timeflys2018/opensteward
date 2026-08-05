"""@tool decorator + FunctionTool — auto schema inference from function signature.

Usage:
    @tool(name="get_weather", description="Get weather for a city")
    async def get_weather(city: str, units: str = "celsius") -> str:
        \"\"\"Get current weather.

        Args:
            city: City name.
            units: Temperature units.
        \"\"\"
        return f"{city}: 20°{units[0].upper()}"
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from typing import Any

from pyclaw.core.agent.tools.registry import ToolContext, ToolResult, error_result, text_result
from pyclaw.models import TextBlock

logger = logging.getLogger(__name__)

try:
    from docstring_parser import parse as parse_docstring

    _HAS_DOCSTRING_PARSER = True
except ImportError:
    _HAS_DOCSTRING_PARSER = False


class FunctionTool:
    """Wraps a user function into the Tool Protocol."""

    def __init__(
        self,
        name: str,
        fn: Any,
        description: str = "",
        tool_class: str = "read",
        parameters: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.fn = fn
        self.description = description or (fn.__doc__ or "").split("\n")[0].strip()
        self.tool_class = tool_class
        self.side_effect = tool_class != "read"
        self.parameters = parameters or _infer_schema(fn)

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.pop("_call_id", "")
        try:
            filtered = {k: v for k, v in args.items() if k in self.parameters.get("properties", {})}
            result = self.fn(**filtered)
            if asyncio.iscoroutine(result):
                result = await result
            return text_result(call_id, str(result))
        except Exception as exc:
            logger.warning("tool %s failed: %s", self.name, exc, exc_info=True)
            return error_result(call_id, f"{self.name}: {exc}")


def tool(
    name: str | None = None,
    *,
    description: str = "",
    tool_class: str = "read",
    parameters: dict[str, Any] | None = None,
) -> Any:
    """Decorator: register a function as a PyClaw tool.

    Can be used bare (@tool) or with arguments (@tool(name="...")).

    Args:
        name: Tool name (defaults to function name).
        description: Tool description (defaults to first line of docstring).
        tool_class: "read" (no side effects) or "write" (has side effects).
        parameters: Manual JSON Schema (auto-inferred if not provided).
    """
    # Bare decorator: @tool (no parentheses)
    if callable(name) and description == "" and tool_class == "read" and parameters is None:
        fn = name
        return FunctionTool(name=fn.__name__, fn=fn)

    def decorator(fn: Any) -> FunctionTool:
        return FunctionTool(
            name=name or fn.__name__,
            fn=fn,
            description=description,
            tool_class=tool_class,
            parameters=parameters,
        )

    return decorator


def _infer_schema(fn: Any) -> dict[str, Any]:
    """Infer JSON Schema from function signature + docstring."""
    sig = inspect.signature(fn)
    properties: dict[str, Any] = {}
    required: list[str] = []
    param_docs: dict[str, str] = {}

    if _HAS_DOCSTRING_PARSER and fn.__doc__:
        try:
            parsed = parse_docstring(fn.__doc__)
            for param in parsed.params:
                param_docs[param.arg_name] = param.description or ""
        except Exception:
            pass

    type_map: dict[Any, str] = {
        str: "string",
        int: "integer",
        float: "number",
        bool: "boolean",
        list: "array",
        dict: "object",
        type(None): "null",
    }

    for param_name, param in sig.parameters.items():
        if param_name in ("self", "cls"):
            continue

        annotation = param.annotation
        if annotation is inspect.Parameter.empty:
            json_type = "string"
        else:
            if isinstance(annotation, str):
                annotation = annotation.strip("'\"")
            json_type = "string"
            for py_type, jtype in type_map.items():
                if annotation is py_type or annotation == py_type or annotation == py_type.__name__:
                    json_type = jtype
                    break

        prop: dict[str, Any] = {"type": json_type}
        if param_name in param_docs:
            prop["description"] = param_docs[param_name]
        if param.default is not inspect.Parameter.empty:
            prop["default"] = param.default

        properties[param_name] = prop

        if param.default is inspect.Parameter.empty:
            required.append(param_name)

    return {
        "type": "object",
        "properties": properties,
        "required": required,
    }
