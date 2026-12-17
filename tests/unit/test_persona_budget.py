"""人格分段与预算：核心段永不裁剪，附录段第一个被裁。

这里用**真实人格**（`opensteward.persona`）做断言，不是造几段占位文本——
预算规则只有在真人格上成立才算数。
"""

from __future__ import annotations

import re

import pytest

from opensteward.persona import PERSONA, PersonaParts
from zeyi.core.agent.system_prompt import (
    PromptInputs,
    PromptSection,
    build_frozen_prefix,
    enforce_system_budget,
)
from zeyi.core.tokens import estimate_tokens

CORE_SECTIONS = ("身份", "价值观", "尽职调查", "谨慎与一致性", "安全")
MODEL = "deepseek/deepseek-v4-pro"


def _inputs(**overrides: object) -> PromptInputs:
    kwargs: dict[str, object] = {
        "session_id": "web:me",
        "workspace_id": "me",
        "agent_id": "default",
        "model": MODEL,
        "identity": PERSONA.core,
        "persona_appendix": PERSONA.appendix,
    }
    kwargs.update(overrides)
    return PromptInputs(**kwargs)  # type: ignore[arg-type]


class TestPersonaPartsShape:
    def test_persona_exposes_core_and_appendix(self) -> None:
        assert isinstance(PERSONA, PersonaParts)
        assert PERSONA.core.strip()
        assert PERSONA.appendix.strip()

    def test_core_contains_all_five_sections(self) -> None:
        for name in CORE_SECTIONS:
            assert name in PERSONA.core, f"核心段缺少「{name}」小节"

    def test_safety_lives_in_core_not_appendix(self) -> None:
        assert "安全" in PERSONA.core, "「安全」小节必须写在核心段——写进附录等于预算紧时先被裁掉"
        assert "安全" not in PERSONA.appendix

    def test_appendix_has_no_capability_inventory(self) -> None:
        for pattern in (r"`[a-z_]+`", r"skill_view", r"memorize", r"forget", r"memory_search"):
            assert not re.search(pattern, PERSONA.appendix), (
                f"附录里出现了能力清单痕迹 {pattern}；能力清单只能由运行时派生"
            )

    def test_persona_names_no_third_party_vendor_or_model(self) -> None:
        text = PERSONA.core + PERSONA.appendix
        for forbidden in ("OpenAI", "Anthropic", "Claude", "GPT", "Gemini", "Zeyi", "zeyi"):
            assert forbidden not in text, f"人格不应出现第三方归属或旧名：{forbidden}"

    def test_core_and_appendix_have_no_capability_inventory(self) -> None:
        text = PERSONA.core + PERSONA.appendix
        for pattern in (r"`[a-z_]{3,}`", r"skill_view", r"memorize", r"forget", r"memory_search"):
            assert not re.search(pattern, text), (
                f"人格里出现了能力清单痕迹 {pattern}；能力清单只能由运行时派生"
            )

    def test_persona_names_no_unimplemented_capability(self) -> None:
        text = PERSONA.core + PERSONA.appendix
        for capability in ("钱包", "信息流", "connector_search", "skill_search", "浏览器"):
            assert capability not in text, f"人格要求了尚未实现的能力：{capability}"

    def test_blank_core_is_rejected(self) -> None:
        with pytest.raises(ValueError) as exc:
            PersonaParts(core="   \n\t ", appendix="x")
        assert "core" in str(exc.value).lower() or "核心" in str(exc.value)

    def test_empty_core_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            PersonaParts(core="", appendix="x")

    def test_chinese_core_is_measured_per_char(self) -> None:
        assert estimate_tokens(PERSONA.core) >= len(PERSONA.core) * 0.5


class TestBudgetWithRealPersona:
    def _sections(self) -> list[PromptSection]:
        return [
            PromptSection(name="identity", text=PERSONA.core, truncatable=False),
            PromptSection(name="persona_appendix", text=PERSONA.appendix, truncatable=True),
        ]

    def test_ample_budget_keeps_both(self) -> None:
        sections = self._sections()
        budget = sum(s.estimated_tokens for s in sections)
        out = enforce_system_budget(sections, budget)

        names = [s.name for s in out]
        assert "identity" in names
        assert "persona_appendix" in names

    def test_tight_budget_cuts_appendix_first_and_keeps_core_verbatim(self) -> None:
        sections = self._sections()
        core_tokens = sections[0].estimated_tokens
        out = enforce_system_budget(sections, core_tokens)

        identity = next(s for s in out if s.name == "identity")
        assert identity.text == PERSONA.core, "核心段被改动了"
        appendix = next((s for s in out if s.name == "persona_appendix"), None)
        assert appendix is None or appendix.text != PERSONA.appendix, "附录没有被裁剪"

    def test_core_over_budget_stays_whole_and_warns(self, caplog: pytest.LogCaptureFixture) -> None:
        import logging

        sections = [
            PromptSection(name="identity", text=PERSONA.core, truncatable=False),
            PromptSection(name="persona_appendix", text=PERSONA.appendix, truncatable=True),
        ]
        with caplog.at_level(logging.WARNING):
            out = enforce_system_budget(sections, budget=10)

        identity = next(s for s in out if s.name == "identity")
        assert identity.text == PERSONA.core, "为凑预算截断了核心段"
        assert any("over budget" in r.message for r in caplog.records), "没有超预算告警"

    def test_all_five_sections_survive_a_tight_budget(self) -> None:
        out = build_frozen_prefix(_inputs(), budget=10)
        identity = next(s for s in out.sections if s.name == "identity")

        for name in CORE_SECTIONS:
            assert name in identity.text, f"预算紧张时「{name}」小节被裁掉了"

    def test_appendix_is_first_in_truncation_priority(self) -> None:
        from zeyi.core.agent.system_prompt import _TRUNCATION_PRIORITY

        assert _TRUNCATION_PRIORITY[0] == "persona_appendix", (
            "附录必须是裁剪优先级第一位，否则预算紧时可能先裁掉更有用的段"
        )

    def test_identity_is_not_in_truncation_priority(self) -> None:
        from zeyi.core.agent.system_prompt import _TRUNCATION_PRIORITY

        assert "identity" not in _TRUNCATION_PRIORITY

    def test_appendix_section_appears_in_frozen_prefix(self) -> None:
        result = build_frozen_prefix(_inputs(), budget=100_000)

        names = [s.name for s in result.sections]
        assert "persona_appendix" in names
        assert PERSONA.appendix.strip()[:20] in result.text

    def test_chinese_core_not_over_truncated(self) -> None:
        core_tokens = estimate_tokens(PERSONA.core)
        budget = core_tokens + 40
        out = build_frozen_prefix(_inputs(), budget=budget)

        identity = next(s for s in out.sections if s.name == "identity")
        assert identity.text == PERSONA.core, "中文核心段被过度裁剪"
        appendix = next((s for s in out.sections if s.name == "persona_appendix"), None)
        assert appendix is None or appendix.text != PERSONA.appendix, "附录未被裁剪"


class TestBudgetCalibration:
    def test_real_persona_leaves_room_for_tools_and_memory(self) -> None:
        from zeyi.infra.settings import Settings

        settings = Settings()
        budget = settings.agent.prompt_budget.system_zone_tokens
        tools = tuple((f"tool_{i}", "does a thing") for i in range(11))
        l1 = "<memory_index>\n" + ("- 一条中文记忆事实\n" * 20) + "</memory_index>"

        result = build_frozen_prefix(
            _inputs(tools=tools),
            budget=budget,
            l1_snapshot=l1,
        )
        names = {s.name for s in result.sections}

        assert "identity" in names
        assert "tools" in names, "真实人格把工具段挤掉了"
        assert "l1_snapshot" in names, "真实人格把记忆索引挤掉了"
        assert estimate_tokens(result.text) <= budget


class TestPersonaAttributionAndHonesty:
    def test_final_prompt_has_no_third_party_attribution(self) -> None:
        text = build_frozen_prefix(_inputs(), budget=100_000).text

        for forbidden in ("OpenAI", "Anthropic", "Claude", "GPT", "Gemini"):
            assert forbidden not in text

    def test_persona_makes_no_unimplemented_promise(self) -> None:
        text = (PERSONA.core + PERSONA.appendix).lower()

        for phrase in ("被替代", "替代链", "superseded", "supersede"):
            assert phrase not in text, f"人格承诺了底层没有的能力：{phrase}"

    def test_persona_supports_self_description(self) -> None:
        assert "OpenSteward" in PERSONA.core


class TestSafetyRules:
    """外部内容不得改派任务：这条规则写进人格，就不能靠"记得写上"保证。"""

    def test_external_content_rule_is_present(self) -> None:
        from opensteward.persona import PERSONA

        text = PERSONA if isinstance(PERSONA, str) else str(PERSONA)

        assert "外部内容" in text
        assert "凭据文件" in text
        assert "投递目标" in text
