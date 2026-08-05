"""Tests for SDK sentinels — NotGiven, Omit."""

from __future__ import annotations

from pyclaw._types import NOT_GIVEN, NotGiven, Omit, not_given, omit


class TestNotGiven:
    def test_not_given_is_not_none(self) -> None:
        assert NOT_GIVEN is not None

    def test_not_given_singleton(self) -> None:
        assert NOT_GIVEN is not_given
        assert isinstance(NOT_GIVEN, NotGiven)

    def test_not_given_repr(self) -> None:
        assert "NOT_GIVEN" in repr(NOT_GIVEN)

    def test_not_given_is_falsy(self) -> None:
        assert not NOT_GIVEN


class TestOmit:
    def test_omit_is_not_none(self) -> None:
        assert omit is not None

    def test_omit_singleton(self) -> None:
        assert isinstance(omit, Omit)

    def test_omit_repr(self) -> None:
        assert "omit" in repr(omit)

    def test_omit_is_falsy(self) -> None:
        assert not omit


class TestSentinelDistinction:
    def test_not_given_distinct_from_omit(self) -> None:
        assert NOT_GIVEN is not omit

    def test_not_given_distinct_from_none(self) -> None:
        assert NOT_GIVEN is not None

    def test_omit_distinct_from_none(self) -> None:
        assert omit is not None
