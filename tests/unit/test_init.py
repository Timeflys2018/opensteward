"""Tests for SDK __init__ public API surface."""

from __future__ import annotations

import unione


class TestPublicAPI:
    def test_version_is_string(self) -> None:
        assert isinstance(unione.__version__, str)

    def test_all_exports_importable(self) -> None:
        for name in unione.__all__:
            assert hasattr(unione, name), f"{name} not importable from unione"

    def test_async_unione_class(self) -> None:
        assert unione.AsyncUnione is not None
        assert callable(unione.AsyncUnione)

    def test_unione_class(self) -> None:
        assert unione.Unione is not None
        assert callable(unione.Unione)

    def test_tool_decorator(self) -> None:
        assert callable(unione.tool)

    def test_error_hierarchy_root(self) -> None:
        assert issubclass(unione.UnioneError, Exception)

    def test_not_given_sentinel(self) -> None:
        assert unione.NOT_GIVEN is not None
        assert unione.NOT_GIVEN is unione.not_given

    def test_omit_sentinel(self) -> None:
        assert unione.omit is not None


class TestModuleRewriting:
    def test_unione_error_module(self) -> None:
        assert unione.UnioneError.__module__ == "unione"

    def test_async_unione_module(self) -> None:
        assert unione.AsyncUnione.__module__ == "unione"

    def test_text_chunk_module(self) -> None:
        assert unione.TextChunk.__module__ in ("unione", "unione.models.agent")
