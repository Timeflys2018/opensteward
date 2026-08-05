"""Unione — Python AI Agent SDK with 4-layer persistent memory."""

from unione._client import AsyncUnione, Unione, RunResponse
from unione._exceptions import (
    UnioneConfigError,
    UnioneError,
    UnioneMemoryError,
    UnioneProviderError,
    UnioneSessionError,
    UnioneTimeoutError,
    UnioneToolError,
)
from unione._types import NOT_GIVEN, NotGiven, Omit, not_given, omit
from unione.events import (
    AgentEvent,
    Done,
    ErrorEvent,
    SubagentProgressBatch,
    TextChunk,
    ToolApprovalRequest,
    ToolCallEnd,
    ToolCallStart,
)
from unione.models import ContentBlock, ImageBlock, TextBlock
from unione.core.hooks import PermissionTier
from unione.tools import FunctionTool, tool

__all__ = [
    "AsyncUnione",
    "Unione",
    "RunResponse",
    "UnioneError",
    "UnioneConfigError",
    "UnioneProviderError",
    "UnioneTimeoutError",
    "UnioneToolError",
    "UnioneMemoryError",
    "UnioneSessionError",
    "NotGiven",
    "NOT_GIVEN",
    "not_given",
    "Omit",
    "omit",
    "AgentEvent",
    "TextChunk",
    "ToolCallStart",
    "ToolCallEnd",
    "Done",
    "ErrorEvent",
    "ToolApprovalRequest",
    "SubagentProgressBatch",
    "tool",
    "FunctionTool",
    "ContentBlock",
    "TextBlock",
    "ImageBlock",
    "PermissionTier",
]

__version__ = "0.2.0"

_locals = locals()
for _name in __all__:
    if not _name.startswith("__"):
        try:
            _locals[_name].__module__ = "unione"
        except (TypeError, AttributeError):
            pass
