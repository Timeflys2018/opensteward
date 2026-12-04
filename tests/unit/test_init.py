"""Tests for SDK __init__ public API surface."""

from __future__ import annotations

import zeyi


class TestPublicAPI:
    def test_version_is_string(self) -> None:
        assert isinstance(zeyi.__version__, str)

    def test_all_exports_importable(self) -> None:
        for name in zeyi.__all__:
            assert hasattr(zeyi, name), f"{name} not importable from zeyi"

    def test_async_zeyi_class(self) -> None:
        assert zeyi.AsyncZeyi is not None
        assert callable(zeyi.AsyncZeyi)

    def test_zeyi_class(self) -> None:
        assert zeyi.Zeyi is not None
        assert callable(zeyi.Zeyi)

    def test_tool_decorator(self) -> None:
        assert callable(zeyi.tool)

    def test_error_hierarchy_root(self) -> None:
        assert issubclass(zeyi.ZeyiError, Exception)

    def test_not_given_sentinel(self) -> None:
        assert zeyi.NOT_GIVEN is not None
        assert zeyi.NOT_GIVEN is zeyi.not_given

    def test_omit_sentinel(self) -> None:
        assert zeyi.omit is not None


class TestModuleRewriting:
    def test_zeyi_error_module(self) -> None:
        assert zeyi.ZeyiError.__module__ == "zeyi"

    def test_async_zeyi_module(self) -> None:
        assert zeyi.AsyncZeyi.__module__ == "zeyi"

    def test_text_chunk_module(self) -> None:
        assert zeyi.TextChunk.__module__ in ("zeyi", "zeyi.models.agent")
