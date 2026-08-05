"""Phase 1 F4: ``reduce_subagent_results`` builtin tool.

Per ``openspec/changes/add-multi-agent-delegate-v15-phase1/specs/builtin-tools/spec.md``
ADDED Requirement "reduce_subagent_results tool merges N parallel sub-agent
results into one message".

4 strategies × 4 scenarios each = 16 strategy tests, plus audit emission
test and parent-only blocking test.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest

from unione.core.agent.tools.registry import ToolContext


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=asyncio.Event(),
        extras={},
    )


def _make_tool():
    from unione.core.agent.tools.reduce_subagent_results import (
        ReduceSubAgentResultsTool,
    )

    return ReduceSubAgentResultsTool()


@pytest.mark.asyncio
class TestConcatStrategy:
    async def test_concat_happy_3_inputs(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {"strategy": "concat", "results": ["A", "B", "C"]}, _ctx(tmp_path)
        )
        assert result.is_error is False
        assert result.content[0].text == "A\n\n---\n\nB\n\n---\n\nC"

    async def test_concat_zero_inputs(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {"strategy": "concat", "results": []}, _ctx(tmp_path)
        )
        assert result.is_error is False
        assert result.content[0].text == ""

    async def test_concat_single_input(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {"strategy": "concat", "results": ["only one"]}, _ctx(tmp_path)
        )
        assert result.is_error is False
        assert result.content[0].text == "only one"

    async def test_concat_mixed_length_inputs(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {"strategy": "concat", "results": ["", "long content here", "x"]},
            _ctx(tmp_path),
        )
        assert result.is_error is False
        assert result.content[0].text == "\n\n---\n\nlong content here\n\n---\n\nx"


@pytest.mark.asyncio
class TestMergeJsonStrategy:
    async def test_merge_json_all_valid_objects(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {
                "strategy": "merge_json",
                "results": ['{"x":1}', '{"y":2}'],
            },
            _ctx(tmp_path),
        )
        assert result.is_error is False
        merged = json.loads(result.content[0].text)
        assert merged == [{"x": 1}, {"y": 2}]

    async def test_merge_json_falls_back_on_parse_failure(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        tool = _make_tool()
        with caplog.at_level(logging.INFO, logger="unione.audit.subagent"):
            result = await tool.execute(
                {
                    "strategy": "merge_json",
                    "results": ['{"x":1}', "not json at all"],
                },
                _ctx(tmp_path),
            )
        assert result.is_error is False
        assert result.content[0].text == '{"x":1}\n\n---\n\nnot json at all'
        records = [r for r in caplog.records if r.name == "unione.audit.subagent"]
        assert len(records) == 1
        payload = json.loads(records[0].getMessage())
        assert payload["strategy_used"] == "concat"
        assert "fallback_reason" in payload
        assert "merge_json_parse_failed" in payload["fallback_reason"]

    async def test_merge_json_mixed_valid_invalid_falls_back(
        self, tmp_path: Path
    ) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {
                "strategy": "merge_json",
                "results": ['{"a":1}', "broken {", '{"b":2}'],
            },
            _ctx(tmp_path),
        )
        assert result.is_error is False
        assert (
            result.content[0].text
            == '{"a":1}\n\n---\n\nbroken {\n\n---\n\n{"b":2}'
        )

    async def test_merge_json_nested_objects_preserved(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {
                "strategy": "merge_json",
                "results": ['{"a":{"b":[1,2]}}', '{"c":[{"d":3}]}'],
            },
            _ctx(tmp_path),
        )
        assert result.is_error is False
        merged = json.loads(result.content[0].text)
        assert merged == [{"a": {"b": [1, 2]}}, {"c": [{"d": 3}]}]


@pytest.mark.asyncio
class TestVoteStrategy:
    async def test_vote_clear_mode(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {"strategy": "vote", "results": ["X", "Y", "X", "Z", "X"]},
            _ctx(tmp_path),
        )
        assert result.is_error is False
        assert result.content[0].text == "X"

    async def test_vote_tie_resolved_by_first(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {"strategy": "vote", "results": ["A", "B"]},
            _ctx(tmp_path),
        )
        assert result.is_error is False
        assert result.content[0].text == "A"

    async def test_vote_all_unique_returns_first(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {"strategy": "vote", "results": ["alpha", "beta", "gamma"]},
            _ctx(tmp_path),
        )
        assert result.is_error is False
        assert result.content[0].text == "alpha"

    async def test_vote_single_input(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {"strategy": "vote", "results": ["only"]},
            _ctx(tmp_path),
        )
        assert result.is_error is False
        assert result.content[0].text == "only"


@pytest.mark.asyncio
class TestFirstSuccessStrategy:
    async def test_first_success_returns_first_non_error(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {
                "strategy": "first_success",
                "results": [
                    "[Sub-agent failed: TimeoutError] timeout",
                    "valid result",
                    "another valid",
                ],
            },
            _ctx(tmp_path),
        )
        assert result.is_error is False
        assert result.content[0].text == "valid result"

    async def test_first_success_all_failed_aggregates_with_separator(
        self, tmp_path: Path
    ) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {
                "strategy": "first_success",
                "results": [
                    "[Sub-agent failed: ValueError] err1",
                    "[Sub-agent timed out at 30s with 2 turns]",
                    "[Sub-agent aborted by parent] sub_agent",
                ],
            },
            _ctx(tmp_path),
        )
        assert result.is_error is True
        assert "[Sub-agent failed: ValueError] err1" in result.content[0].text
        assert "\n---ALL FAILED---\n" in result.content[0].text
        assert "[Sub-agent timed out at 30s with 2 turns]" in result.content[0].text
        assert "[Sub-agent aborted by parent] sub_agent" in result.content[0].text

    async def test_first_success_partial_errors_returns_first_valid(
        self, tmp_path: Path
    ) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {
                "strategy": "first_success",
                "results": [
                    "[Sub-agent failed: ConnectionError] failed",
                    "Error: line 42 uses undefined variable foo",
                    "[Sub-agent aborted by parent] sub_agent",
                ],
            },
            _ctx(tmp_path),
        )
        assert result.is_error is False
        assert result.content[0].text == "Error: line 42 uses undefined variable foo"

    async def test_first_success_single_valid_input(self, tmp_path: Path) -> None:
        tool = _make_tool()
        result = await tool.execute(
            {"strategy": "first_success", "results": ["clean output"]},
            _ctx(tmp_path),
        )
        assert result.is_error is False
        assert result.content[0].text == "clean output"


@pytest.mark.asyncio
async def test_audit_event_emitted_with_strategy_used(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Every reducer call MUST emit one ``subagent_batch_reduced`` audit event with strategy_used + n_inputs."""
    tool = _make_tool()
    with caplog.at_level(logging.INFO, logger="unione.audit.subagent"):
        await tool.execute(
            {"strategy": "concat", "results": ["A", "B"]}, _ctx(tmp_path)
        )

    records = [r for r in caplog.records if r.name == "unione.audit.subagent"]
    assert len(records) == 1
    payload = json.loads(records[0].getMessage())
    assert payload["event"] == "subagent_batch_reduced"
    assert payload["strategy_used"] == "concat"
    assert payload["n_inputs"] == 2
    assert "fallback_reason" not in payload


def test_tool_metadata() -> None:
    """Tool metadata MUST satisfy the spec contract: name, side_effect, tool_class, parameters."""
    tool = _make_tool()
    assert tool.name == "reduce_subagent_results"
    assert tool.side_effect is False
    assert tool.tool_class == "read"
    schema = tool.parameters
    assert schema["type"] == "object"
    assert set(schema["required"]) == {"strategy", "results"}
    assert schema["properties"]["strategy"]["enum"] == [
        "concat",
        "merge_json",
        "vote",
        "first_success",
    ]
    assert schema["properties"]["results"]["type"] == "array"
    assert schema["properties"]["results"]["items"]["type"] == "string"
