"""Zeyi — Python AI Agent SDK with 4-layer persistent memory."""

from zeyi._client import AsyncZeyi, Zeyi, RunResponse
from zeyi._exceptions import (
    ZeyiConfigError,
    ZeyiError,
    ZeyiMemoryError,
    ZeyiProviderError,
    ZeyiSessionError,
    ZeyiTimeoutError,
    ZeyiToolError,
)
from zeyi._types import NOT_GIVEN, NotGiven, Omit, not_given, omit
from zeyi.events import (
    AgentEvent,
    Done,
    ErrorEvent,
    SubagentProgressBatch,
    TextChunk,
    ToolApprovalRequest,
    ToolCallEnd,
    ToolCallStart,
)
from zeyi.models import ContentBlock, ImageBlock, TextBlock
from zeyi.core.hooks import PermissionTier
from zeyi.tools import FunctionTool, tool

__all__ = [
    "AsyncZeyi",
    "Zeyi",
    "RunResponse",
    "ZeyiError",
    "ZeyiConfigError",
    "ZeyiProviderError",
    "ZeyiTimeoutError",
    "ZeyiToolError",
    "ZeyiMemoryError",
    "ZeyiSessionError",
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
            _locals[_name].__module__ = "zeyi"
        except (TypeError, AttributeError):
            pass
