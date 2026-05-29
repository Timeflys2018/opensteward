from __future__ import annotations

from pyclaw.core.agent.system_prompt import (
    PromptInputs,
    subagent_advisory_section,
)


def _inputs(
    *,
    registry_size: int = 0,
    handoff_enabled: bool = False,
    any_manifest_has_can_handoff_to: bool = False,
    max_handoff_chain_length: int = 5,
) -> PromptInputs:
    return PromptInputs(
        session_id="s",
        workspace_id="w",
        agent_id="a",
        model="m",
        subagent_registry_size=registry_size,
        handoff_enabled=handoff_enabled,
        any_manifest_has_can_handoff_to=any_manifest_has_can_handoff_to,
        max_handoff_chain_length=max_handoff_chain_length,
    )


class TestVariantA:
    def test_registry_empty_returns_none(self) -> None:
        assert subagent_advisory_section(_inputs(registry_size=0)) is None

    def test_registry_empty_with_handoff_enabled_still_none(self) -> None:
        result = subagent_advisory_section(
            _inputs(registry_size=0, handoff_enabled=True)
        )
        assert result is None


class TestVariantB:
    def test_registry_nonempty_no_handoff_returns_phase12_only(self) -> None:
        result = subagent_advisory_section(
            _inputs(
                registry_size=3,
                handoff_enabled=False,
                any_manifest_has_can_handoff_to=False,
            )
        )
        assert result is not None
        assert "## Sub-Agent Fan-Out" in result
        assert "## Cross-Agent Handoff" not in result
        assert "request_handoff" not in result


class TestVariantC:
    def test_handoff_enabled_cap_ge_2_includes_phase3_block(self) -> None:
        result = subagent_advisory_section(
            _inputs(
                registry_size=3,
                handoff_enabled=True,
                max_handoff_chain_length=5,
            )
        )
        assert result is not None
        assert "## Sub-Agent Fan-Out" in result
        assert "## Cross-Agent Handoff" in result
        assert "request_handoff" in result
        assert "handoff_chain_id" in result
        assert "merged_from_chains" in result
        assert "hop cap" in result.lower()

    def test_can_handoff_to_set_triggers_variant_c_even_if_disabled(self) -> None:
        result = subagent_advisory_section(
            _inputs(
                registry_size=3,
                handoff_enabled=False,
                any_manifest_has_can_handoff_to=True,
                max_handoff_chain_length=5,
            )
        )
        assert result is not None
        assert "## Cross-Agent Handoff" in result
        assert "administratively limited" not in result

    def test_byte_stable_across_calls(self) -> None:
        inputs = _inputs(
            registry_size=3, handoff_enabled=True, max_handoff_chain_length=5
        )
        results = [subagent_advisory_section(inputs) for _ in range(20)]
        assert all(r == results[0] for r in results)


class TestVariantD:
    def test_cap_1_returns_disabled_mode_block(self) -> None:
        result = subagent_advisory_section(
            _inputs(
                registry_size=3,
                handoff_enabled=True,
                max_handoff_chain_length=1,
            )
        )
        assert result is not None
        assert "## Sub-Agent Fan-Out" in result
        assert "## Cross-Agent Handoff (administratively limited)" in result
        assert "administratively limited" in result
        assert (
            "DO NOT attempt" in result
            or "do not retry" in result.lower()
        )

    def test_cap_1_does_not_include_enabled_block_text(self) -> None:
        result = subagent_advisory_section(
            _inputs(
                registry_size=3,
                handoff_enabled=True,
                max_handoff_chain_length=1,
            )
        )
        assert "merged_from_chains" not in result


class TestPhase12ByteCompat:
    def test_phase12_advisory_unchanged_when_handoff_disabled(self) -> None:
        result = subagent_advisory_section(
            _inputs(registry_size=3, handoff_enabled=False)
        )
        assert "## Sub-Agent Fan-Out" in result
        assert result.endswith("compress them into a single message.")


class TestPhase3SubSectionTokenBudget:
    def test_phase3_paragraph_under_120_tokens(self) -> None:
        full = subagent_advisory_section(
            _inputs(
                registry_size=3,
                handoff_enabled=True,
                max_handoff_chain_length=5,
            )
        )
        base = subagent_advisory_section(
            _inputs(registry_size=3, handoff_enabled=False)
        )
        added = full[len(base):]
        approx_tokens = len(added) // 4
        assert approx_tokens <= 120, (
            f"Phase 3 advisory section approx {approx_tokens} tokens, exceeds 120"
        )
