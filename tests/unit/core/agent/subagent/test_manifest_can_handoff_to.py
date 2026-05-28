from __future__ import annotations

import pytest
from pydantic import ValidationError

from pyclaw.core.agent.subagent.manifest import AgentManifest


def _base(**overrides):
    fields = {"name": "coder", "description": "Writes code"}
    fields.update(overrides)
    return AgentManifest.model_validate(fields)


class TestCanHandoffToParse:
    def test_default_none(self) -> None:
        m = _base()
        assert m.can_handoff_to is None

    def test_whitelist_parsed(self) -> None:
        m = _base(can_handoff_to=["reviewer", "security-auditor"])
        assert m.can_handoff_to == ["reviewer", "security-auditor"]

    def test_unknown_target_at_parse_time_accepted(self) -> None:
        m = _base(can_handoff_to=["unknown-agent"])
        assert m.can_handoff_to == ["unknown-agent"]


class TestCanHandoffToValidation:
    def test_empty_list_rejected(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            _base(can_handoff_to=[])
        assert "empty list is ambiguous" in str(exc_info.value)

    def test_uppercase_entry_rejected(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            _base(can_handoff_to=["Reviewer"])
        assert "lowercase" in str(exc_info.value).lower() or "format" in str(
            exc_info.value
        ).lower()

    def test_special_chars_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _base(can_handoff_to=["reviewer!"])
        with pytest.raises(ValidationError):
            _base(can_handoff_to=["$reviewer"])
        with pytest.raises(ValidationError):
            _base(can_handoff_to=["reviewer/foo"])

    def test_duplicate_entries_rejected(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            _base(can_handoff_to=["reviewer", "reviewer"])
        assert "duplicate" in str(exc_info.value).lower()


class TestCrossFieldConsistency:
    def test_can_handoff_to_with_allowed_tools_excluding_request_handoff_rejected(
        self,
    ) -> None:
        with pytest.raises(ValidationError) as exc_info:
            _base(
                can_handoff_to=["reviewer"],
                allowed_tools=["read", "grep"],
            )
        msg = str(exc_info.value)
        assert "can_handoff_to" in msg
        assert "request_handoff" in msg

    def test_can_handoff_to_with_allowed_tools_including_request_handoff_accepted(
        self,
    ) -> None:
        m = _base(
            can_handoff_to=["reviewer"],
            allowed_tools=["read", "grep", "request_handoff"],
        )
        assert m.can_handoff_to == ["reviewer"]

    def test_can_handoff_to_with_allowed_tools_none_accepted(self) -> None:
        m = _base(can_handoff_to=["reviewer"])
        assert m.allowed_tools is None
        assert m.can_handoff_to == ["reviewer"]


class TestPhase12BackwardCompat:
    def test_existing_manifest_without_field_loads_unchanged(self) -> None:
        m = _base(
            model="anthropic/claude-opus-4-7",
            allowed_tools=["read", "grep"],
            max_turns=20,
            timeout_seconds=120.0,
            omit_memory_context=True,
        )
        assert m.can_handoff_to is None
        assert m.allowed_tools == ["read", "grep"]
        assert m.omit_memory_context is True

    def test_cross_ecosystem_extra_fields_ignored(self) -> None:
        m = _base(
            mode="subagent",
            paths=["src/**/*.tsx"],
            **{"disable-model-invocation": True},
        )
        assert m.can_handoff_to is None
        assert m.name == "coder"
