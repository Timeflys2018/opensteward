"""Tests for ~/.openclaw/ → ~/.unione/ default migration + deprecation warning.

Spec: openspec/changes/cleanup-home-dir-naming/specs/{subagent-system,skill-discovery}/spec.md

Verifies:
  - SubAgentSettings.managed_subagents_dir defaults to ~/.unione/agents
  - SkillSettings.managed_skills_dir defaults to ~/.unione/skills
  - CONFIG_SEARCH_PATHS includes ~/.unione/unione.json (not ~/.openclaw/unione.json)
  - Explicit JSON / env-var overrides continue to work (backward compat)
  - Deprecation warning fires conditionally (legacy populated + new empty)
  - Deprecation warning is silent for fresh installs / explicit overrides / already-migrated
  - Deprecation warning is idempotent per process
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from unione.infra.settings import (
    CONFIG_SEARCH_PATHS,
    SkillSettings,
    SubAgentSettings,
    _DEPRECATION_WARNING_FIRED,
    _maybe_warn_legacy_home_dir,
)


@pytest.fixture(autouse=True)
def _reset_deprecation_guard():
    _DEPRECATION_WARNING_FIRED.clear()
    yield
    _DEPRECATION_WARNING_FIRED.clear()


class TestDefaultsMigrated:
    def test_managed_subagents_dir_default_is_unione(self):
        assert SubAgentSettings().managed_subagents_dir == "~/.unione/agents"

    def test_managed_skills_dir_default_is_unione(self):
        assert SkillSettings().managed_skills_dir == "~/.unione/skills"

    def test_config_search_path_includes_unione_fallback(self):
        assert "~/.unione/unione.json" in CONFIG_SEARCH_PATHS
        assert "~/.openclaw/unione.json" not in CONFIG_SEARCH_PATHS


class TestExplicitOverridesHonored:
    def test_explicit_override_managed_skills_dir(self):
        s = SkillSettings.model_validate(
            {"managed_skills_dir": "~/.openclaw/skills"}
        )
        assert s.managed_skills_dir == "~/.openclaw/skills"

    def test_explicit_override_managed_subagents_dir(self):
        s = SubAgentSettings.model_validate(
            {"managedSubagentsDir": "~/.openclaw/agents"}
        )
        assert s.managed_subagents_dir == "~/.openclaw/agents"


class TestDeprecationWarningConditional:
    def _legacy_populated_new_empty(self, home: Path, leaf: str) -> tuple[Path, Path]:
        legacy = home / ".openclaw" / leaf
        new = home / ".unione" / leaf
        legacy.mkdir(parents=True, exist_ok=True)
        (legacy / "test.md").write_text("---\nname: x\n---\n")
        return legacy, new

    def test_warning_fires_when_legacy_populated_new_empty(
        self, tmp_path: Path, monkeypatch, caplog
    ):
        monkeypatch.setenv("HOME", str(tmp_path))
        self._legacy_populated_new_empty(tmp_path, "agents")

        with caplog.at_level(logging.WARNING, logger="unione.settings"):
            _maybe_warn_legacy_home_dir(
                setting_name="managedSubagentsDir",
                effective_path="~/.unione/agents",
                default_path="~/.unione/agents",
                legacy_path="~/.openclaw/agents",
            )

        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "~/.openclaw/agents" in warnings[0].getMessage()
        assert "mv" in warnings[0].getMessage()

    def test_warning_silent_for_fresh_install(
        self, tmp_path: Path, monkeypatch, caplog
    ):
        monkeypatch.setenv("HOME", str(tmp_path))

        with caplog.at_level(logging.WARNING, logger="unione.settings"):
            _maybe_warn_legacy_home_dir(
                setting_name="managedSubagentsDir",
                effective_path="~/.unione/agents",
                default_path="~/.unione/agents",
                legacy_path="~/.openclaw/agents",
            )

        assert [r for r in caplog.records if r.levelno == logging.WARNING] == []

    def test_warning_silent_when_explicit_override(
        self, tmp_path: Path, monkeypatch, caplog
    ):
        monkeypatch.setenv("HOME", str(tmp_path))
        self._legacy_populated_new_empty(tmp_path, "agents")

        with caplog.at_level(logging.WARNING, logger="unione.settings"):
            _maybe_warn_legacy_home_dir(
                setting_name="managedSubagentsDir",
                effective_path="/custom/path/agents",
                default_path="~/.unione/agents",
                legacy_path="~/.openclaw/agents",
            )

        assert [r for r in caplog.records if r.levelno == logging.WARNING] == []

    def test_warning_silent_when_already_migrated(
        self, tmp_path: Path, monkeypatch, caplog
    ):
        monkeypatch.setenv("HOME", str(tmp_path))
        self._legacy_populated_new_empty(tmp_path, "agents")
        new = tmp_path / ".unione" / "agents"
        new.mkdir(parents=True, exist_ok=True)
        (new / "migrated.md").write_text("---\nname: m\n---\n")

        with caplog.at_level(logging.WARNING, logger="unione.settings"):
            _maybe_warn_legacy_home_dir(
                setting_name="managedSubagentsDir",
                effective_path="~/.unione/agents",
                default_path="~/.unione/agents",
                legacy_path="~/.openclaw/agents",
            )

        assert [r for r in caplog.records if r.levelno == logging.WARNING] == []

    def test_warning_idempotent_per_process(
        self, tmp_path: Path, monkeypatch, caplog
    ):
        monkeypatch.setenv("HOME", str(tmp_path))
        self._legacy_populated_new_empty(tmp_path, "agents")

        with caplog.at_level(logging.WARNING, logger="unione.settings"):
            for _ in range(3):
                _maybe_warn_legacy_home_dir(
                    setting_name="managedSubagentsDir",
                    effective_path="~/.unione/agents",
                    default_path="~/.unione/agents",
                    legacy_path="~/.openclaw/agents",
                )

        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1


class TestDeprecationWarningSkills:
    def test_skills_warning_independent_of_agents(
        self, tmp_path: Path, monkeypatch, caplog
    ):
        monkeypatch.setenv("HOME", str(tmp_path))
        legacy = tmp_path / ".openclaw" / "skills"
        legacy.mkdir(parents=True, exist_ok=True)
        (legacy / "github").mkdir()
        (legacy / "github" / "SKILL.md").write_text("---\nname: github\n---\n")

        with caplog.at_level(logging.WARNING, logger="unione.settings"):
            _maybe_warn_legacy_home_dir(
                setting_name="managedSkillsDir",
                effective_path="~/.unione/skills",
                default_path="~/.unione/skills",
                legacy_path="~/.openclaw/skills",
            )

        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "skills" in warnings[0].getMessage()
