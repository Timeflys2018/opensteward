from __future__ import annotations

import pytest
from pydantic import ValidationError

from zeyi.infra.settings import SubAgentSettings


class TestMaxHandoffChainLength:
    def test_default_5(self) -> None:
        settings = SubAgentSettings()
        assert settings.max_handoff_chain_length == 5

    def test_validation_ge_1_le_20(self) -> None:
        with pytest.raises(ValidationError):
            SubAgentSettings(max_handoff_chain_length=0)
        SubAgentSettings(max_handoff_chain_length=1)

        with pytest.raises(ValidationError):
            SubAgentSettings(max_handoff_chain_length=21)
        SubAgentSettings(max_handoff_chain_length=20)


class TestHandoffEnabled:
    def test_default_true(self) -> None:
        settings = SubAgentSettings()
        assert settings.handoff_enabled is True

    def test_can_be_disabled(self) -> None:
        settings = SubAgentSettings(handoff_enabled=False)
        assert settings.handoff_enabled is False


class TestPendingHandoffTtlTurns:
    def test_default_3_range_1_10(self) -> None:
        settings = SubAgentSettings()
        assert settings.pending_handoff_ttl_turns == 3

        with pytest.raises(ValidationError):
            SubAgentSettings(pending_handoff_ttl_turns=0)
        SubAgentSettings(pending_handoff_ttl_turns=1)

        with pytest.raises(ValidationError):
            SubAgentSettings(pending_handoff_ttl_turns=11)
        SubAgentSettings(pending_handoff_ttl_turns=10)


class TestHandoffReverseLookupEnabled:
    def test_default_true(self) -> None:
        settings = SubAgentSettings()
        assert settings.handoff_reverse_lookup_enabled is True

    def test_can_be_disabled(self) -> None:
        settings = SubAgentSettings(handoff_reverse_lookup_enabled=False)
        assert settings.handoff_reverse_lookup_enabled is False


class TestHandoffPhase3DeployGraceWindow:
    def test_default_1800(self) -> None:
        settings = SubAgentSettings()
        assert settings.handoff_phase3_deploy_grace_window_s == 1800

    def test_range_0_to_86400(self) -> None:
        with pytest.raises(ValidationError):
            SubAgentSettings(handoff_phase3_deploy_grace_window_s=-1)
        SubAgentSettings(handoff_phase3_deploy_grace_window_s=0)
        SubAgentSettings(handoff_phase3_deploy_grace_window_s=86400)

        with pytest.raises(ValidationError):
            SubAgentSettings(handoff_phase3_deploy_grace_window_s=86401)


class TestPhase12FieldsUntouched:
    def test_existing_fields_unchanged(self) -> None:
        settings = SubAgentSettings()
        assert settings.enabled is True
        assert settings.max_depth == 1
        assert settings.max_parallel_per_turn == 5
        assert settings.managed_subagents_dir == "~/.opensteward/agents"
