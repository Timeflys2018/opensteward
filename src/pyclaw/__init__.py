"""PyClaw — Python AI Agent SDK with 4-layer persistent memory."""

from pyclaw._client import AsyncPyClaw, PyClaw, RunResponse
from pyclaw._exceptions import (
    PyClawConfigError,
    PyClawError,
    PyClawMemoryError,
    PyClawProviderError,
    PyClawSessionError,
    PyClawTimeoutError,
    PyClawToolError,
)
from pyclaw._types import NOT_GIVEN, NotGiven, Omit, not_given, omit
from pyclaw.events import (
    AgentEvent,
    Done,
    ErrorEvent,
    SubagentProgressBatch,
    TextChunk,
    ToolApprovalRequest,
    ToolCallEnd,
    ToolCallStart,
)
from pyclaw.models import ContentBlock, ImageBlock, TextBlock
from pyclaw.core.hooks import PermissionTier
from pyclaw.tools import FunctionTool, tool

__all__ = [
    "AsyncPyClaw",
    "PyClaw",
    "RunResponse",
    "PyClawError",
    "PyClawConfigError",
    "PyClawProviderError",
    "PyClawTimeoutError",
    "PyClawToolError",
    "PyClawMemoryError",
    "PyClawSessionError",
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
            _locals[_name].__module__ = "pyclaw"
        except (TypeError, AttributeError):
            pass
