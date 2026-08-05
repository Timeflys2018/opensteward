from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from unione.infra.settings import SkillSettings
from unione.skills.discovery import discover_skills

MINIMAL_SKILL_MD = dedent("""\
    ---
    name: {name}
    description: "{description}"
    ---
    Body of {name}.
""")


def _make_skill(root: Path, name: str, *, description: str = "test") -> Path:
    skill_dir = root / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text(MINIMAL_SKILL_MD.format(name=name, description=description))
    return skill_file


def _settings(
    *,
    ws_root: Path,
    personal_agents: Path | None = None,
    personal_claude: Path | None = None,
    managed: Path | None = None,
) -> SkillSettings:
    return SkillSettings(
        workspace_skills_dir="skills",
        project_agents_skills_dir=".agents/skills",
        project_claude_skills_dir=".claude/skills",
        managed_skills_dir=str(managed if managed else ws_root / "_no_managed"),
        personal_agents_skills_dir=str(
            personal_agents if personal_agents else ws_root / "_no_personal_agents"
        ),
        personal_claude_skills_dir=str(
            personal_claude if personal_claude else ws_root / "_no_personal_claude"
        ),
        bundled_skills_dir=None,
    )


class TestPersonalClaudeDiscovery:
    def test_personal_claude_discovered_by_default(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        ws = tmp_path / "ws"
        ws.mkdir()
        personal_claude = tmp_path / "personal_claude"
        personal_claude.mkdir()
        _make_skill(personal_claude, "code-review", description="claude version")

        result = discover_skills(
            ws, settings=_settings(ws_root=tmp_path, personal_claude=personal_claude)
        )
        assert len(result) == 1
        assert result[0].name == "code-review"

    def test_project_claude_discovered_by_default(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        ws = tmp_path / "ws"
        ws.mkdir()
        proj_claude = ws / ".claude" / "skills"
        proj_claude.mkdir(parents=True)
        _make_skill(proj_claude, "internal-ops")

        result = discover_skills(ws, settings=_settings(ws_root=tmp_path))
        names = [s.name for s in result]
        assert "internal-ops" in names


class TestDisableEnvHatch:
    @pytest.mark.parametrize("value", ["1", "true", "yes", "on", "TRUE"])
    def test_truthy_env_skips_both_claude_paths(self, tmp_path, monkeypatch, value):
        monkeypatch.setenv("UNIONE_DISABLE_CLAUDE_SKILLS", value)
        ws = tmp_path / "ws"
        ws.mkdir()
        personal_claude = tmp_path / "personal_claude"
        personal_claude.mkdir()
        _make_skill(personal_claude, "claude-only-personal")
        proj_claude = ws / ".claude" / "skills"
        proj_claude.mkdir(parents=True)
        _make_skill(proj_claude, "claude-only-project")

        result = discover_skills(
            ws, settings=_settings(ws_root=tmp_path, personal_claude=personal_claude)
        )
        names = {s.name for s in result}
        assert "claude-only-personal" not in names
        assert "claude-only-project" not in names

    def test_disabled_env_does_not_break_other_paths(self, tmp_path, monkeypatch):
        monkeypatch.setenv("UNIONE_DISABLE_CLAUDE_SKILLS", "1")
        ws = tmp_path / "ws"
        ws.mkdir()
        ws_skills = ws / "skills"
        ws_skills.mkdir()
        _make_skill(ws_skills, "workspace-skill")
        personal_agents = tmp_path / "personal_agents"
        personal_agents.mkdir()
        _make_skill(personal_agents, "personal-agent-skill")

        result = discover_skills(
            ws,
            settings=_settings(ws_root=tmp_path, personal_agents=personal_agents),
        )
        names = {s.name for s in result}
        assert "workspace-skill" in names
        assert "personal-agent-skill" in names

    @pytest.mark.parametrize("value", ["", "0", "false", "no", "off"])
    def test_falsy_or_unset_env_keeps_claude_paths(self, tmp_path, monkeypatch, value):
        if value == "":
            monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        else:
            monkeypatch.setenv("UNIONE_DISABLE_CLAUDE_SKILLS", value)
        ws = tmp_path / "ws"
        ws.mkdir()
        personal_claude = tmp_path / "personal_claude"
        personal_claude.mkdir()
        _make_skill(personal_claude, "claude-personal")

        result = discover_skills(
            ws, settings=_settings(ws_root=tmp_path, personal_claude=personal_claude)
        )
        names = {s.name for s in result}
        assert "claude-personal" in names


class TestPrecedence:
    def test_personal_agents_beats_personal_claude_on_collision(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        ws = tmp_path / "ws"
        ws.mkdir()
        personal_claude = tmp_path / "personal_claude"
        personal_claude.mkdir()
        _make_skill(personal_claude, "review", description="from personal-claude")
        personal_agents = tmp_path / "personal_agents"
        personal_agents.mkdir()
        _make_skill(personal_agents, "review", description="from personal-agents")

        result = discover_skills(
            ws,
            settings=_settings(
                ws_root=tmp_path,
                personal_agents=personal_agents,
                personal_claude=personal_claude,
            ),
        )
        by_name = {s.name: s for s in result}
        assert by_name["review"].description == "from personal-agents"

    def test_project_agents_beats_project_claude_on_collision(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        ws = tmp_path / "ws"
        ws.mkdir()
        proj_claude = ws / ".claude" / "skills"
        proj_claude.mkdir(parents=True)
        _make_skill(proj_claude, "lint", description="from project-claude")
        proj_agents = ws / ".agents" / "skills"
        proj_agents.mkdir(parents=True)
        _make_skill(proj_agents, "lint", description="from project-agents")

        result = discover_skills(ws, settings=_settings(ws_root=tmp_path))
        by_name = {s.name: s for s in result}
        assert by_name["lint"].description == "from project-agents"

    def test_project_claude_beats_managed_on_collision(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        ws = tmp_path / "ws"
        ws.mkdir()
        proj_claude = ws / ".claude" / "skills"
        proj_claude.mkdir(parents=True)
        _make_skill(proj_claude, "deploy", description="from project-claude")
        managed = tmp_path / "managed"
        managed.mkdir()
        _make_skill(managed, "deploy", description="from managed")

        result = discover_skills(
            ws, settings=_settings(ws_root=tmp_path, managed=managed)
        )
        by_name = {s.name: s for s in result}
        assert by_name["deploy"].description == "from project-claude"

    def test_personal_claude_beats_bundled_on_collision(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        ws = tmp_path / "ws"
        ws.mkdir()
        bundled = tmp_path / "bundled"
        bundled.mkdir()
        _make_skill(bundled, "build", description="from bundled")
        personal_claude = tmp_path / "personal_claude"
        personal_claude.mkdir()
        _make_skill(personal_claude, "build", description="from personal-claude")

        settings = _settings(ws_root=tmp_path, personal_claude=personal_claude)
        settings = SkillSettings(
            workspace_skills_dir=settings.workspace_skills_dir,
            project_agents_skills_dir=settings.project_agents_skills_dir,
            project_claude_skills_dir=settings.project_claude_skills_dir,
            managed_skills_dir=settings.managed_skills_dir,
            personal_agents_skills_dir=settings.personal_agents_skills_dir,
            personal_claude_skills_dir=settings.personal_claude_skills_dir,
            bundled_skills_dir=str(bundled),
        )
        result = discover_skills(ws, settings=settings)
        by_name = {s.name: s for s in result}
        assert by_name["build"].description == "from personal-claude"

    def test_workspace_still_beats_everything(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        ws = tmp_path / "ws"
        ws.mkdir()
        ws_skills = ws / "skills"
        ws_skills.mkdir()
        _make_skill(ws_skills, "x", description="workspace")
        proj_claude = ws / ".claude" / "skills"
        proj_claude.mkdir(parents=True)
        _make_skill(proj_claude, "x", description="project-claude")
        proj_agents = ws / ".agents" / "skills"
        proj_agents.mkdir(parents=True)
        _make_skill(proj_agents, "x", description="project-agents")

        result = discover_skills(ws, settings=_settings(ws_root=tmp_path))
        assert {s.name: s.description for s in result}["x"] == "workspace"


class TestBackwardCompat:
    def test_no_claude_dirs_present_behaves_like_before(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        ws = tmp_path / "ws"
        ws.mkdir()
        ws_skills = ws / "skills"
        ws_skills.mkdir()
        _make_skill(ws_skills, "only-workspace")

        result = discover_skills(ws, settings=_settings(ws_root=tmp_path))
        assert len(result) == 1
        assert result[0].name == "only-workspace"

    def test_missing_claude_dirs_no_error(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UNIONE_DISABLE_CLAUDE_SKILLS", raising=False)
        ws = tmp_path / "ws"
        ws.mkdir()
        result = discover_skills(ws, settings=_settings(ws_root=tmp_path))
        assert result == []
