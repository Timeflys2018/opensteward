"""Tests for SDK __init__ public API surface."""

from __future__ import annotations

import pyclaw


class TestPublicAPI:
    def test_version_is_string(self) -> None:
        assert isinstance(pyclaw.__version__, str)

    def test_all_exports_importable(self) -> None:
        for name in pyclaw.__all__:
            assert hasattr(pyclaw, name), f"{name} not importable from pyclaw"

    def test_async_pyclaw_class(self) -> None:
        assert pyclaw.AsyncPyClaw is not None
        assert callable(pyclaw.AsyncPyClaw)

    def test_pyclaw_class(self) -> None:
        assert pyclaw.PyClaw is not None
        assert callable(pyclaw.PyClaw)

    def test_tool_decorator(self) -> None:
        assert callable(pyclaw.tool)

    def test_error_hierarchy_root(self) -> None:
        assert issubclass(pyclaw.PyClawError, Exception)

    def test_not_given_sentinel(self) -> None:
        assert pyclaw.NOT_GIVEN is not None
        assert pyclaw.NOT_GIVEN is pyclaw.not_given

    def test_omit_sentinel(self) -> None:
        assert pyclaw.omit is not None


class TestModuleRewriting:
    def test_pyclaw_error_module(self) -> None:
        assert pyclaw.PyClawError.__module__ == "pyclaw"

    def test_async_pyclaw_module(self) -> None:
        assert pyclaw.AsyncPyClaw.__module__ == "pyclaw"

    def test_text_chunk_module(self) -> None:
        assert pyclaw.TextChunk.__module__ in ("pyclaw", "pyclaw.models.agent")
