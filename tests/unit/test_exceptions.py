"""Tests for SDK error hierarchy."""

from __future__ import annotations

import pytest

from pyclaw._exceptions import (
    PyClawConfigError,
    PyClawError,
    PyClawMemoryError,
    PyClawProviderError,
    PyClawSessionError,
    PyClawTimeoutError,
    PyClawToolError,
)


class TestPyClawError:
    def test_is_exception(self) -> None:
        assert issubclass(PyClawError, Exception)

    def test_can_be_raised(self) -> None:
        with pytest.raises(PyClawError, match="test error"):
            raise PyClawError("test error")


class TestSubclassHierarchy:
    @pytest.mark.parametrize(
        "exc_class",
        [
            PyClawConfigError,
            PyClawProviderError,
            PyClawTimeoutError,
            PyClawToolError,
            PyClawMemoryError,
            PyClawSessionError,
        ],
    )
    def test_subclass_of_pyclaw_error(self, exc_class: type) -> None:
        assert issubclass(exc_class, PyClawError)


class TestPyClawProviderError:
    def test_has_provider_and_status(self) -> None:
        exc = PyClawProviderError("openai", 429, "rate limited")
        assert exc.provider == "openai"
        assert exc.status == 429

    def test_message_format(self) -> None:
        exc = PyClawProviderError("anthropic", 500, "internal error")
        assert "anthropic" in str(exc)
        assert "500" in str(exc)


class TestPyClawTimeoutError:
    def test_has_kind_and_limit(self) -> None:
        exc = PyClawTimeoutError("run", 300.0)
        assert exc.kind == "run"
        assert exc.limit_s == 300.0

    def test_message_format(self) -> None:
        exc = PyClawTimeoutError("idle", 60.0)
        assert "idle" in str(exc)
        assert "60" in str(exc)


class TestPyClawToolError:
    def test_has_tool_name(self) -> None:
        exc = PyClawToolError("bash", "command failed")
        assert exc.tool_name == "bash"

    def test_message_format(self) -> None:
        exc = PyClawToolError("read", "file not found")
        assert "read" in str(exc)
