"""Tests for SDK error hierarchy."""

from __future__ import annotations

import pytest

from unione._exceptions import (
    UnioneConfigError,
    UnioneError,
    UnioneMemoryError,
    UnioneProviderError,
    UnioneSessionError,
    UnioneTimeoutError,
    UnioneToolError,
)


class TestUnioneError:
    def test_is_exception(self) -> None:
        assert issubclass(UnioneError, Exception)

    def test_can_be_raised(self) -> None:
        with pytest.raises(UnioneError, match="test error"):
            raise UnioneError("test error")


class TestSubclassHierarchy:
    @pytest.mark.parametrize(
        "exc_class",
        [
            UnioneConfigError,
            UnioneProviderError,
            UnioneTimeoutError,
            UnioneToolError,
            UnioneMemoryError,
            UnioneSessionError,
        ],
    )
    def test_subclass_of_unione_error(self, exc_class: type) -> None:
        assert issubclass(exc_class, UnioneError)


class TestUnioneProviderError:
    def test_has_provider_and_status(self) -> None:
        exc = UnioneProviderError("openai", 429, "rate limited")
        assert exc.provider == "openai"
        assert exc.status == 429

    def test_message_format(self) -> None:
        exc = UnioneProviderError("anthropic", 500, "internal error")
        assert "anthropic" in str(exc)
        assert "500" in str(exc)


class TestUnioneTimeoutError:
    def test_has_kind_and_limit(self) -> None:
        exc = UnioneTimeoutError("run", 300.0)
        assert exc.kind == "run"
        assert exc.limit_s == 300.0

    def test_message_format(self) -> None:
        exc = UnioneTimeoutError("idle", 60.0)
        assert "idle" in str(exc)
        assert "60" in str(exc)


class TestUnioneToolError:
    def test_has_tool_name(self) -> None:
        exc = UnioneToolError("bash", "command failed")
        assert exc.tool_name == "bash"

    def test_message_format(self) -> None:
        exc = UnioneToolError("read", "file not found")
        assert "read" in str(exc)
