"""Tests for tool output compressor (OH-1)."""
from __future__ import annotations

import pytest

from pyclaw.core.agent.tools.output_compressor import (
    BUILTIN_RULES,
    CompressionRule,
    CompressionStats,
    apply_strategies,
    compress_tool_result,
)
from pyclaw.models import TextBlock, ToolResult


def _make_result(text: str, tool_call_id: str = "tc_1") -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call_id,
        content=[TextBlock(text=text)],
        is_error=False,
    )


class TestStripAnsi:
    def test_removes_color_codes(self) -> None:
        rule = CompressionRule(tool_name="bash", strategies=("strip_ansi",))
        text = "\x1b[32mSuccess\x1b[0m: \x1b[1;31mError\x1b[0m"
        result = apply_strategies(text, rule)
        assert result == "Success: Error"

    def test_preserves_plain_text(self) -> None:
        rule = CompressionRule(tool_name="bash", strategies=("strip_ansi",))
        text = "plain text without ansi"
        assert apply_strategies(text, rule) == text


class TestCollapseWhitespace:
    def test_collapses_blank_lines(self) -> None:
        rule = CompressionRule(tool_name="bash", strategies=("collapse_whitespace",))
        text = "line1\n\n\n\n\nline2"
        result = apply_strategies(text, rule)
        assert result == "line1\n\nline2"

    def test_strips_trailing_spaces(self) -> None:
        rule = CompressionRule(tool_name="bash", strategies=("collapse_whitespace",))
        text = "line1   \nline2\t\nline3"
        result = apply_strategies(text, rule)
        assert result == "line1\nline2\nline3"


class TestHeadTail:
    def test_short_text_unchanged(self) -> None:
        rule = CompressionRule(
            tool_name="bash",
            strategies=("head_tail",),
            head_lines=5,
            tail_lines=5,
            max_chars_before_head_tail=1000,
        )
        text = "line1\nline2\nline3"
        assert apply_strategies(text, rule) == text

    def test_long_text_truncated(self) -> None:
        lines = [f"line {i}" for i in range(100)]
        text = "\n".join(lines)
        rule = CompressionRule(
            tool_name="bash",
            strategies=("head_tail",),
            head_lines=5,
            tail_lines=3,
            max_chars_before_head_tail=100,
        )
        result = apply_strategies(text, rule)
        assert "line 0" in result
        assert "line 4" in result
        assert "line 97" in result
        assert "line 99" in result
        assert "lines omitted" in result
        assert "line 50" not in result


class TestRegexReplace:
    def test_applies_replacements(self) -> None:
        rule = CompressionRule(
            tool_name="bash",
            strategies=("regex_replace",),
            regex_replacements=(
                (r"^DEBUG: .*$", ""),
                (r"INFO: ", ""),
            ),
        )
        text = "DEBUG: verbose stuff\nINFO: important\nDEBUG: more noise"
        result = apply_strategies(text, rule)
        assert "verbose stuff" not in result
        assert "important" in result
        assert "more noise" not in result


class TestCompressionRuleMatching:
    def test_matches_tool_name(self) -> None:
        rule = CompressionRule(tool_name="bash")
        assert rule.matches("bash", "", "")
        assert not rule.matches("read", "", "")

    def test_matches_argv_pattern(self) -> None:
        rule = CompressionRule(tool_name="bash", argv_pattern=r"\bgit\s+diff\b")
        assert rule.matches("bash", "git diff HEAD", "")
        assert not rule.matches("bash", "git status", "")

    def test_matches_stdout_pattern(self) -> None:
        rule = CompressionRule(tool_name="bash", stdout_pattern=r"FAILED")
        assert rule.matches("bash", "", "3 FAILED, 10 passed")
        assert not rule.matches("bash", "", "all passed")


class TestBuiltinRules:
    def test_git_diff_rule_exists(self) -> None:
        matched = [r for r in BUILTIN_RULES if r.matches("bash", "git diff HEAD", "")]
        assert len(matched) >= 1
        assert "strip_ansi" in matched[0].strategies

    def test_pytest_rule_exists(self) -> None:
        matched = [r for r in BUILTIN_RULES if r.matches("bash", "pytest tests/", "")]
        assert len(matched) >= 1

    def test_npm_install_rule_exists(self) -> None:
        matched = [r for r in BUILTIN_RULES if r.matches("bash", "npm install", "")]
        assert len(matched) >= 1

    def test_web_fetch_rule_exists(self) -> None:
        matched = [r for r in BUILTIN_RULES if r.matches("web_fetch", "", "")]
        assert len(matched) >= 1

    def test_generic_bash_fallback_via_compress(self) -> None:
        result = _make_result("\x1b[32mhello\x1b[0m")
        compressed, stats = compress_tool_result(result, "bash", "echo hello")
        content = compressed.content[0]
        assert isinstance(content, TextBlock)
        assert "\x1b[" not in content.text
        assert "hello" in content.text


class TestCompressToolResult:
    def test_strips_ansi_from_git_status(self) -> None:
        text = "\x1b[32mM  src/main.py\x1b[0m\n\x1b[31mD  old.py\x1b[0m"
        result = _make_result(text)
        compressed, stats = compress_tool_result(result, "bash", "git status")
        content = compressed.content[0]
        assert isinstance(content, TextBlock)
        assert "\x1b[" not in content.text
        assert "M  src/main.py" in content.text
        assert stats.saved_chars > 0

    def test_disabled_passthrough(self) -> None:
        result = _make_result("\x1b[32mtest\x1b[0m")
        compressed, stats = compress_tool_result(result, "bash", "git status", enabled=False)
        assert compressed.content[0].text == "\x1b[32mtest\x1b[0m"
        assert stats.original_chars == 0

    def test_non_matching_tool_passthrough(self) -> None:
        result = _make_result("some output")
        compressed, stats = compress_tool_result(result, "memorize", "")
        assert compressed.content[0].text == "some output"
        assert stats.saved_chars == 0

    def test_preserves_tool_call_id(self) -> None:
        result = _make_result("test", tool_call_id="tc_42")
        compressed, _ = compress_tool_result(result, "bash", "echo hi")
        assert compressed.tool_call_id == "tc_42"

    def test_preserves_is_error(self) -> None:
        result = ToolResult(
            tool_call_id="tc_1",
            content=[TextBlock(text="\x1b[31merror\x1b[0m")],
            is_error=True,
        )
        compressed, _ = compress_tool_result(result, "bash", "git status")
        assert compressed.is_error is True

    def test_empty_content_passthrough(self) -> None:
        result = ToolResult(tool_call_id="tc_1", content=[], is_error=False)
        compressed, stats = compress_tool_result(result, "bash", "echo")
        assert compressed.content == []
        assert stats.original_chars == 0

    def test_dict_args_extracts_command(self) -> None:
        result = _make_result("\x1b[32mok\x1b[0m")
        compressed, stats = compress_tool_result(
            result, "bash", {"command": "git diff HEAD"}
        )
        content = compressed.content[0]
        assert isinstance(content, TextBlock)
        assert "\x1b[" not in content.text

    def test_head_tail_on_large_git_diff(self) -> None:
        lines = [f"diff --git a/file{i}.py b/file{i}.py\n+added line {i} with padding " + "x" * 80 for i in range(200)]
        text = "\n".join(lines)
        result = _make_result(text)
        compressed, stats = compress_tool_result(result, "bash", "git diff HEAD")
        content = compressed.content[0]
        assert isinstance(content, TextBlock)
        assert "file0.py" in content.text
        assert "lines omitted" in content.text
        assert stats.saved_chars > 0

    def test_web_fetch_collapse(self) -> None:
        text = "Title\n\n\n\n\nContent\n\n\n\n\nFooter"
        result = _make_result(text)
        compressed, _ = compress_tool_result(result, "web_fetch", "")
        content = compressed.content[0]
        assert isinstance(content, TextBlock)
        assert "\n\n\n" not in content.text


class TestCompressionStats:
    def test_compression_ratio(self) -> None:
        stats = CompressionStats(original_chars=100, compressed_chars=60)
        assert stats.saved_chars == 40
        assert abs(stats.compression_ratio - 0.4) < 0.01

    def test_zero_original(self) -> None:
        stats = CompressionStats(original_chars=0, compressed_chars=0)
        assert stats.compression_ratio == 0.0


class TestCustomRules:
    def test_custom_rule_overrides_builtin(self) -> None:
        custom = (
            CompressionRule(
                tool_name="bash",
                argv_pattern=r"\bgit\s+status\b",
                strategies=("regex_replace",),
                regex_replacements=(
                    (r"^On branch .*$", "[branch info hidden]"),
                ),
            ),
        )
        text = "On branch main\nM src/main.py"
        result = _make_result(text)
        compressed, _ = compress_tool_result(result, "bash", "git status", rules=custom)
        content = compressed.content[0]
        assert isinstance(content, TextBlock)
        assert "[branch info hidden]" in content.text


class TestStrategyChaining:
    def test_strategies_applied_in_order(self) -> None:
        rule = CompressionRule(
            tool_name="bash",
            strategies=("strip_ansi", "collapse_whitespace"),
        )
        text = "\x1b[32mline1\x1b[0m   \n\n\n\n\x1b[31mline2\x1b[0m"
        result = apply_strategies(text, rule)
        assert "\x1b[" not in result
        assert "\n\n\n" not in result
        assert "line1" in result
        assert "line2" in result
