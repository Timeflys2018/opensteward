from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from pyclaw.core.agent.subagent import AgentManifest, SubAgentRegistry
from pyclaw.infra.settings import SubAgentSettings


def _write(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(body), encoding="utf-8")


def _settings_for(tmp_path: Path) -> SubAgentSettings:
    return SubAgentSettings(
        workspace_subagents_dir="agents",
        project_subagents_dir=".agents/agents",
        project_claude_subagents_dir=".claude/agents",
        personal_subagents_dir=str(tmp_path / "personal" / ".agents" / "agents"),
        managed_subagents_dir=str(tmp_path / "managed" / ".openclaw" / "agents"),
    )


class TestEmptyDiscovery:
    def test_no_directories_exist(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        assert registry.list_all() == []
        assert len(registry) == 0
        assert registry.get("anything") is None

    def test_empty_dir_exists_but_no_md_files(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        (ws / "agents").mkdir(parents=True)
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        assert registry.list_all() == []


class TestSingleLayer:
    def test_workspace_layer_discovery(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        _write(
            ws / "agents" / "oracle.md",
            """\
            ---
            name: oracle
            description: Deep reasoning
            ---
            Body.
            """,
        )
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        assert len(registry) == 1
        manifest = registry.get("oracle")
        assert manifest is not None
        assert manifest.name == "oracle"
        assert manifest.source == "workspace"

    def test_managed_layer_discovery(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        _write(
            tmp_path / "managed" / ".openclaw" / "agents" / "librarian.md",
            """\
            ---
            name: librarian
            description: Reference researcher
            ---
            """,
        )
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        manifest = registry.get("librarian")
        assert manifest is not None
        assert manifest.source == "managed"


class TestPriorityMerge:
    def test_workspace_overrides_managed(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        _write(
            tmp_path / "managed" / ".openclaw" / "agents" / "oracle.md",
            """\
            ---
            name: oracle
            description: Managed version
            ---
            """,
        )
        _write(
            ws / "agents" / "oracle.md",
            """\
            ---
            name: oracle
            description: Workspace version
            ---
            """,
        )
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        manifest = registry.get("oracle")
        assert manifest is not None
        assert manifest.description == "Workspace version"
        assert manifest.source == "workspace"

    def test_managed_overrides_personal(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        _write(
            tmp_path / "personal" / ".agents" / "agents" / "oracle.md",
            """\
            ---
            name: oracle
            description: Personal version
            ---
            """,
        )
        _write(
            tmp_path / "managed" / ".openclaw" / "agents" / "oracle.md",
            """\
            ---
            name: oracle
            description: Managed version
            ---
            """,
        )
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        manifest = registry.get("oracle")
        assert manifest is not None
        assert manifest.description == "Managed version"
        assert manifest.source == "managed"

    def test_project_agents_overrides_project_claude(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        _write(
            ws / ".claude" / "agents" / "oracle.md",
            """\
            ---
            name: oracle
            description: claude version
            ---
            """,
        )
        _write(
            ws / ".agents" / "agents" / "oracle.md",
            """\
            ---
            name: oracle
            description: agents version
            ---
            """,
        )
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        assert registry.get("oracle").description == "agents version"
        assert registry.get("oracle").source == "project_agents"


class TestParseErrorHandling:
    def test_bad_manifest_skipped_others_loaded(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        _write(
            ws / "agents" / "broken.md",
            "no frontmatter here\n",
        )
        _write(
            ws / "agents" / "oracle.md",
            """\
            ---
            name: oracle
            description: Deep reasoning
            ---
            """,
        )
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        assert "broken" not in registry
        assert "oracle" in registry

    def test_filename_mismatch_skipped(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        _write(
            ws / "agents" / "oracle.md",
            """\
            ---
            name: librarian
            description: x
            ---
            """,
        )
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        assert len(registry) == 0


class TestProgrammaticRegister:
    def test_register_with_default_source(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        manifest = AgentManifest(name="test-persona", description="for tests")
        registry.register("test-persona", manifest)
        assert registry.get("test-persona").source == "user"

    def test_register_with_custom_source(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        manifest = AgentManifest(name="plug", description="from plugin")
        registry.register("plug", manifest, source="plugin:superpowers")
        assert registry.get("plug").source == "plugin:superpowers"

    def test_register_name_mismatch_raises(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        manifest = AgentManifest(name="oracle", description="x")
        with pytest.raises(ValueError, match="does not match"):
            registry.register("not-oracle", manifest)


class TestListBySource:
    def test_groups_by_source_label(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        _write(
            tmp_path / "managed" / ".openclaw" / "agents" / "oracle.md",
            """\
            ---
            name: oracle
            description: x
            ---
            """,
        )
        _write(
            ws / "agents" / "code-reviewer.md",
            """\
            ---
            name: code-reviewer
            description: y
            ---
            """,
        )
        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        grouped = registry.list_by_source()
        assert "managed" in grouped
        assert "workspace" in grouped
        assert [m.name for m in grouped["managed"]] == ["oracle"]
        assert [m.name for m in grouped["workspace"]] == ["code-reviewer"]


class TestFixtureOracle:
    def test_bundled_test_fixture_loads(self, tmp_path: Path) -> None:
        fixture = Path(__file__).parents[4] / "fixtures" / "agents" / "oracle.md"
        assert fixture.is_file(), f"missing test fixture: {fixture}"

        ws = tmp_path / "ws"
        managed = tmp_path / "managed" / ".openclaw" / "agents"
        managed.mkdir(parents=True)
        (managed / "oracle.md").write_text(fixture.read_text(encoding="utf-8"))

        registry = SubAgentRegistry(_settings_for(tmp_path), workspace_path=ws)
        manifest = registry.get("oracle")
        assert manifest is not None
        assert manifest.source == "managed"
        assert manifest.model == "anthropic/claude-opus-4-7"
        assert manifest.allowed_tools == ["read", "grep"]
        assert manifest.max_turns == 10
