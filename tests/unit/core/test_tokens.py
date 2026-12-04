"""token 计量的单一实现。

规则来自 design D4：
- CJK 类（Han 各区段含扩展区、全角假名、谚文、全角形式）每个字符计 1。
- 其余字符（含半角假名、半角数字）每 4 个字符计 1，向上取整。
- 空串 0；非 str 抛 TypeError；同一字符串在任何调用点得到同一数值。
"""

from __future__ import annotations

import pytest

from zeyi.core.tokens import estimate_tokens, truncate_to_tokens


class TestEstimateTokens:
    def test_pure_ascii_counts_one_per_four_chars(self) -> None:
        assert estimate_tokens("a" * 400) == 100

    def test_pure_ascii_rounds_up(self) -> None:
        # 7 个字符 -> ceil(7/4) = 2，而不是整除的 1
        assert estimate_tokens("a" * 7) == 2

    def test_pure_han_counts_one_per_char(self) -> None:
        assert estimate_tokens("中" * 400) == 400

    def test_han_extension_b_counts_one_per_char(self) -> None:
        # U+20000 起为扩展 B 区，同属 CJK
        assert estimate_tokens("\U00020000" * 400) == 400

    def test_fullwidth_kana_counts_one_per_char(self) -> None:
        # 全角片假名 U+30A2
        assert estimate_tokens("\u30a2" * 400) == 400

    def test_hangul_counts_one_per_char(self) -> None:
        assert estimate_tokens("\uac00" * 400) == 400

    def test_fullwidth_digits_count_one_per_char(self) -> None:
        # 全角数字 U+FF11
        assert estimate_tokens("\uff11" * 400) == 400

    def test_halfwidth_digits_count_one_per_four(self) -> None:
        assert estimate_tokens("1" * 400) == 100

    def test_halfwidth_kana_is_not_cjk(self) -> None:
        # 半角片假名 U+FF71 属全角形式区之外的半角假名，按非 CJK 计
        assert estimate_tokens("\uff71" * 400) == 100

    def test_mixed_cjk_and_ascii(self) -> None:
        # 200 汉字 + 400 ASCII -> 200 + 100 = 300
        assert estimate_tokens("中" * 200 + "a" * 400) == 300

    def test_mixed_order_does_not_matter(self) -> None:
        assert estimate_tokens("a" * 400 + "中" * 200) == 300

    def test_empty_string_is_zero(self) -> None:
        assert estimate_tokens("") == 0

    def test_whitespace_only_does_not_raise(self) -> None:
        assert estimate_tokens("   \n\t ") >= 1

    def test_non_str_raises_type_error(self) -> None:
        with pytest.raises(TypeError):
            estimate_tokens(b"bytes")  # type: ignore[arg-type]

    def test_none_raises_type_error(self) -> None:
        with pytest.raises(TypeError):
            estimate_tokens(None)  # type: ignore[arg-type]

    def test_deterministic_across_calls(self) -> None:
        text = "中英混排 mixed 文本 123"
        assert estimate_tokens(text) == estimate_tokens(text)

    def test_monotonic_under_appending(self) -> None:
        # 追加任何字符都不会让估算变小——裁剪用二分依赖这一性质
        text = "中a文b"
        prev = estimate_tokens(text)
        for ch in "中a文b1　ア":
            text += ch
            cur = estimate_tokens(text)
            assert cur >= prev
            prev = cur


class TestTruncateToTokens:
    def test_budget_zero_returns_empty(self) -> None:
        assert truncate_to_tokens("中文字符", 0) == ""

    def test_empty_input_returns_empty(self) -> None:
        assert truncate_to_tokens("", 10) == ""

    def test_chinese_truncates_to_budget(self) -> None:
        text = "中" * 100
        out = truncate_to_tokens(text, 30)
        assert out == "中" * 30
        assert estimate_tokens(out) <= 30

    def test_ascii_truncates_by_four(self) -> None:
        text = "a" * 400
        out = truncate_to_tokens(text, 10)
        assert out == "a" * 40
        assert estimate_tokens(out) <= 10

    def test_result_is_prefix_of_input(self) -> None:
        text = "中a文b字c符d"
        out = truncate_to_tokens(text, 3)
        assert text.startswith(out)

    def test_never_exceeds_budget(self) -> None:
        text = "中a文b" * 50
        for budget in range(0, 40):
            out = truncate_to_tokens(text, budget)
            assert estimate_tokens(out) <= budget

    def test_is_longest_fitting_prefix_for_chinese(self) -> None:
        text = "中" * 20
        out = truncate_to_tokens(text, 7)
        assert len(out) == 7

    def test_long_text_terminates(self) -> None:
        text = "中文混排abc" * 2000
        out = truncate_to_tokens(text, 100)
        assert estimate_tokens(out) <= 100

    def test_budget_beyond_text_returns_whole_text(self) -> None:
        text = "短文本"
        assert truncate_to_tokens(text, 1000) == text

    def test_non_str_raises_type_error(self) -> None:
        with pytest.raises(TypeError):
            truncate_to_tokens(b"bytes", 10)  # type: ignore[arg-type]
