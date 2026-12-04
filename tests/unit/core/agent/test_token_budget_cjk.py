"""中文预算：裁剪与超长消息拦截必须按真实 token 计量。

这两个行为在旧实现里都用 `len(text) // 4` 折算，中文被低估约 4 倍：
- 裁剪：中文段永远不会超预算，于是"预算"对中文形同虚设；
- 超长拦截：中文长消息的字符数远小于字符阈值，于是绕过安全网。

本文件先于实现写，用来证明修复前确实是红的。
"""

from __future__ import annotations

from zeyi.core.agent.compaction.hardening import filter_oversized_messages
from zeyi.core.agent.system_prompt import (
    PromptInputs,
    PromptSection,
    build_frozen_prefix,
    enforce_system_budget,
)
from zeyi.core.tokens import estimate_tokens


def _inputs() -> PromptInputs:
    return PromptInputs(
        session_id="web:me:s:x",
        workspace_id="me",
        agent_id="default",
        model="deepseek/deepseek-v4-pro",
        tools=(),
    )


class TestTruncationUsesRealTokens:
    """超预算时必须真的裁，且裁完真的在预算内。"""

    def test_chinese_section_is_truncated_to_budget(self) -> None:
        sections = [
            PromptSection(name="identity", text="id", truncatable=False),
            PromptSection(name="skills", text="中" * 200),
        ]
        out = enforce_system_budget(sections, budget=100)

        joined = "\n\n".join(s.text for s in out)
        assert estimate_tokens(joined) <= 100, "裁剪后仍在预算之外"

    def test_chinese_section_is_not_wholly_dropped(self) -> None:
        # 200 token 的段、预算 100、只能整段删或裁剪：应当裁剪保留前半，而不是整段消失
        sections = [PromptSection(name="skills", text="中" * 200)]
        out = enforce_system_budget(sections, budget=100)

        assert [s.name for s in out] == ["skills"], "整段被删掉了，应该裁剪保留"
        assert out[0].text, "裁剪结果为空"
        assert out[0].text == "中" * len(out[0].text), "裁剪结果不是原文前缀"

    def test_mixed_text_ending_in_ascii_is_truncated_to_budget(self) -> None:
        # 100 汉字 + 400 ASCII：真实约 100 + 100 = 200 token
        text = "中" * 100 + "a" * 400
        sections = [PromptSection(name="skills", text=text)]
        out = enforce_system_budget(sections, budget=150)

        assert out, "整段被删掉了"
        assert estimate_tokens(out[0].text) <= 150
        assert text.startswith(out[0].text), "裁剪结果不是原文前缀"

    def test_truncation_result_token_count_matches_breakdown(self) -> None:
        sections = [PromptSection(name="skills", text="中" * 120)]
        out = enforce_system_budget(sections, budget=60)

        for s in out:
            assert s.estimated_tokens == estimate_tokens(s.text)

    def test_frozen_prefix_respects_budget_with_chinese_l1(self) -> None:
        big_l1 = "<memory_index>\n" + ("- 很长的中文记忆内容\n" * 300) + "</memory_index>"
        result = build_frozen_prefix(_inputs(), budget=300, l1_snapshot=big_l1)

        assert estimate_tokens(result.text) <= 300, "冻结前缀超出预算"

    def test_identity_is_never_truncated(self) -> None:
        sections = [
            PromptSection(name="identity", text="中" * 50, truncatable=False),
            PromptSection(name="skills", text="中" * 200),
        ]
        out = enforce_system_budget(sections, budget=60)

        identity = next(s for s in out if s.name == "identity")
        assert identity.text == "中" * 50, "不可裁剪段被改动了"


class TestOversizedMessageUsesRealTokens:
    """超长拦截必须按 token 判定，中文长消息不能被字符数放过。"""

    def test_chinese_message_over_token_threshold_is_omitted(self) -> None:
        # context_window=1000, fraction=0.5 -> 阈值 500 token；600 汉字 = 600 token
        msgs = [{"role": "user", "content": "中" * 600}]
        out = filter_oversized_messages(msgs, context_window=1000, oversized_fraction=0.5)

        assert out[0]["content"].startswith("[omitted oversized message"), (
            "600 汉字（约 600 token）超过 500 token 阈值，却没有被拦截"
        )

    def test_han_extension_message_over_token_threshold_is_omitted(self) -> None:
        msgs = [{"role": "user", "content": "\U00020000" * 600}]
        out = filter_oversized_messages(msgs, context_window=1000, oversized_fraction=0.5)

        assert out[0]["content"].startswith("[omitted oversized message")

    def test_english_message_just_below_threshold_is_kept(self) -> None:
        # 1900 ASCII = 475 token < 500，不应被误拦
        msgs = [{"role": "user", "content": "x" * 1900}]
        out = filter_oversized_messages(msgs, context_window=1000, oversized_fraction=0.5)

        assert out[0]["content"] == "x" * 1900, "英文长消息被提前拦截"

    def test_english_message_over_threshold_is_omitted(self) -> None:
        # 2400 ASCII = 600 token > 500
        msgs = [{"role": "user", "content": "x" * 2400}]
        out = filter_oversized_messages(msgs, context_window=1000, oversized_fraction=0.5)

        assert out[0]["content"].startswith("[omitted oversized message")

    def test_small_mixed_message_passthrough(self) -> None:
        msgs = [{"role": "user", "content": "中a文b"}]
        out = filter_oversized_messages(msgs, context_window=1000, oversized_fraction=0.5)

        assert out[0]["content"] == "中a文b"
