from __future__ import annotations

import json

from pyclaw.models.agent import TextBlock, ToolResult


class TestToolResultMetadataField:
    def test_metadata_field_optional_default_none(self) -> None:
        result = ToolResult(
            tool_call_id="abc",
            content=[TextBlock(text="result")],
        )
        assert result.metadata is None

    def test_metadata_can_be_set_to_dict(self) -> None:
        result = ToolResult(
            tool_call_id="abc",
            content=[TextBlock(text="result")],
            metadata={"handoff_request": {"target": "reviewer", "task": "review"}},
        )
        assert result.metadata == {
            "handoff_request": {"target": "reviewer", "task": "review"}
        }


class TestToolResultByteIdentityWithExcludeNone:
    def test_dump_excludes_metadata_key_when_none(self) -> None:
        result = ToolResult(
            tool_call_id="abc",
            content=[TextBlock(text="hello")],
            is_error=False,
        )
        dumped = result.model_dump(exclude_none=True)
        assert "metadata" not in dumped
        assert set(dumped.keys()) == {"tool_call_id", "content", "is_error"}

    def test_dump_includes_metadata_when_set(self) -> None:
        result = ToolResult(
            tool_call_id="abc",
            content=[TextBlock(text="hello")],
            metadata={"handoff_request": {"target": "reviewer"}},
        )
        dumped = result.model_dump(exclude_none=True)
        assert "metadata" in dumped
        assert dumped["metadata"] == {"handoff_request": {"target": "reviewer"}}

    def test_json_dump_excludes_metadata_when_none(self) -> None:
        result = ToolResult(
            tool_call_id="abc",
            content=[TextBlock(text="hello")],
        )
        json_str = result.model_dump_json(exclude_none=True)
        assert "metadata" not in json_str
        parsed = json.loads(json_str)
        assert "metadata" not in parsed


class TestPhase12BackwardCompat:
    def test_phase12_construction_keyword(self) -> None:
        result = ToolResult(
            tool_call_id="x",
            content=[TextBlock(text="ok")],
            is_error=False,
        )
        assert result.metadata is None
        assert result.is_error is False

    def test_is_error_true_with_no_metadata(self) -> None:
        result = ToolResult(
            tool_call_id="x",
            content=[TextBlock(text="error")],
            is_error=True,
        )
        assert result.is_error is True
        assert result.metadata is None
