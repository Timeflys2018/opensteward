"""PyClaw SDK error hierarchy.

All errors inherit from PyClawError. Users can catch any SDK error
with `except PyClawError` or catch specific categories.
"""

from __future__ import annotations


class PyClawError(Exception):
    """Base exception for all PyClaw SDK errors."""


class PyClawConfigError(PyClawError):
    """Configuration is invalid or incomplete."""


class PyClawProviderError(PyClawError):
    """LLM provider returned an error."""

    def __init__(self, provider: str, status: int, message: str) -> None:
        super().__init__(f"[{provider}] HTTP {status}: {message}")
        self.provider = provider
        self.status = status


class PyClawTimeoutError(PyClawError):
    """Operation timed out."""

    def __init__(self, kind: str, limit_s: float) -> None:
        super().__init__(f"{kind} timeout after {limit_s}s")
        self.kind = kind
        self.limit_s = limit_s


class PyClawToolError(PyClawError):
    """Tool execution failed."""

    def __init__(self, tool_name: str, message: str) -> None:
        super().__init__(f"[{tool_name}] {message}")
        self.tool_name = tool_name


class PyClawMemoryError(PyClawError):
    """Memory operation failed."""


class PyClawSessionError(PyClawError):
    """Session operation failed."""
