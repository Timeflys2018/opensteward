"""Unione SDK error hierarchy.

All errors inherit from UnioneError. Users can catch any SDK error
with `except UnioneError` or catch specific categories.
"""

from __future__ import annotations


class UnioneError(Exception):
    """Base exception for all Unione SDK errors."""


class UnioneConfigError(UnioneError):
    """Configuration is invalid or incomplete."""


class UnioneProviderError(UnioneError):
    """LLM provider returned an error."""

    def __init__(self, provider: str, status: int, message: str) -> None:
        super().__init__(f"[{provider}] HTTP {status}: {message}")
        self.provider = provider
        self.status = status


class UnioneTimeoutError(UnioneError):
    """Operation timed out."""

    def __init__(self, kind: str, limit_s: float) -> None:
        super().__init__(f"{kind} timeout after {limit_s}s")
        self.kind = kind
        self.limit_s = limit_s


class UnioneToolError(UnioneError):
    """Tool execution failed."""

    def __init__(self, tool_name: str, message: str) -> None:
        super().__init__(f"[{tool_name}] {message}")
        self.tool_name = tool_name


class UnioneMemoryError(UnioneError):
    """Memory operation failed."""


class UnioneSessionError(UnioneError):
    """Session operation failed."""
