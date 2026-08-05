"""Sentinel types for distinguishing 'not passed' from 'explicitly None'."""

from __future__ import annotations


class NotGiven:
    """Sentinel for 'user did not pass this argument'."""

    def __repr__(self) -> str:
        return "NOT_GIVEN"

    def __bool__(self) -> bool:
        return False


NOT_GIVEN = NotGiven()
not_given = NOT_GIVEN


class Omit:
    """Sentinel for 'omit this field from serialization'."""

    def __repr__(self) -> str:
        return "omit"

    def __bool__(self) -> bool:
        return False


omit = Omit()
