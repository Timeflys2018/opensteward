"""Tests for SDK error hierarchy."""

from __future__ import annotations

import pytest

from zeyi._exceptions import (
    ZeyiConfigError,
    ZeyiError,
    ZeyiMemoryError,
    ZeyiProviderError,
    ZeyiSessionError,
    ZeyiTimeoutError,
    ZeyiToolError,
)


class TestZeyiError:
    def test_is_exception(self) -> None:
        assert issubclass(ZeyiError, Exception)

    def test_can_be_raised(self) -> None:
        with pytest.raises(ZeyiError, match="test error"):
            raise ZeyiError("test error")


class TestSubclassHierarchy:
    @pytest.mark.parametrize(
        "exc_class",
        [
            ZeyiConfigError,
            ZeyiProviderError,
            ZeyiTimeoutError,
            ZeyiToolError,
            ZeyiMemoryError,
            ZeyiSessionError,
        ],
    )
    def test_subclass_of_zeyi_error(self, exc_class: type) -> None:
        assert issubclass(exc_class, ZeyiError)


class TestZeyiProviderError:
    def test_has_provider_and_status(self) -> None:
        exc = ZeyiProviderError("openai", 429, "rate limited")
        assert exc.provider == "openai"
        assert exc.status == 429

    def test_message_format(self) -> None:
        exc = ZeyiProviderError("anthropic", 500, "internal error")
        assert "anthropic" in str(exc)
        assert "500" in str(exc)


class TestZeyiTimeoutError:
    def test_has_kind_and_limit(self) -> None:
        exc = ZeyiTimeoutError("run", 300.0)
        assert exc.kind == "run"
        assert exc.limit_s == 300.0

    def test_message_format(self) -> None:
        exc = ZeyiTimeoutError("idle", 60.0)
        assert "idle" in str(exc)
        assert "60" in str(exc)


class TestZeyiToolError:
    def test_has_tool_name(self) -> None:
        exc = ZeyiToolError("bash", "command failed")
        assert exc.tool_name == "bash"

    def test_message_format(self) -> None:
        exc = ZeyiToolError("read", "file not found")
        assert "read" in str(exc)
