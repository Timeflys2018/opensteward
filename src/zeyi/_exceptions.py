"""Zeyi SDK error hierarchy.

All errors inherit from ZeyiError. Users can catch any SDK error
with `except ZeyiError` or catch specific categories.
"""

from __future__ import annotations


class ZeyiError(Exception):
    """Base exception for all Zeyi SDK errors."""


class ZeyiConfigError(ZeyiError):
    """Configuration is invalid or incomplete."""


class ZeyiProviderError(ZeyiError):
    """LLM provider returned an error."""

    def __init__(self, provider: str, status: int, message: str) -> None:
        super().__init__(f"[{provider}] HTTP {status}: {message}")
        self.provider = provider
        self.status = status


class ZeyiTimeoutError(ZeyiError):
    """Operation timed out."""

    def __init__(self, kind: str, limit_s: float) -> None:
        super().__init__(f"{kind} timeout after {limit_s}s")
        self.kind = kind
        self.limit_s = limit_s


class ZeyiToolError(ZeyiError):
    """Tool execution failed."""

    def __init__(self, tool_name: str, message: str) -> None:
        super().__init__(f"[{tool_name}] {message}")
        self.tool_name = tool_name


class ZeyiMemoryError(ZeyiError):
    """Memory operation failed."""


class ZeyiSessionError(ZeyiError):
    """Session operation failed."""
