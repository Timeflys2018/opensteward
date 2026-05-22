from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest
from pydantic import ValidationError

from pyclaw.core.agent.subagent import AgentManifest, parse_agent_md
from pyclaw.skills.models import SkillParseError


def _write_agent_md(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / f"{name}.md"
    path.write_text(content, encoding="utf-8")
    return path


class TestAgentManifestSchema:
    def test_minimum_valid_manifest(self) -> None:
        m = AgentManifest(name="oracle", description="Deep reasoning specialist")
        assert m.name == "oracle"
        assert m.description == "Deep reasoning specialist"
        assert m.model is None
        assert m.allowed_tools is None
        assert m.max_turns is None
        assert m.timeout_seconds is None
        assert m.system_prompt == ""
        assert m.source == "user"

    def test_missing_name_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AgentManifest(description="No name field")  # type: ignore[call-arg]

    def test_missing_description_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AgentManifest(name="oracle")  # type: ignore[call-arg]

    def test_name_format_uppercase_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AgentManifest(name="Oracle", description="x")

    def test_name_format_starts_with_digit_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AgentManifest(name="1oracle", description="x")

    def test_name_too_long_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AgentManifest(name="a" * 65, description="x")

    def test_description_too_long_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AgentManifest(name="oracle", description="x" * 1025)

    def test_tools_alias_normalized_to_allowed_tools(self) -> None:
        m = AgentManifest(name="reviewer", description="x", tools=["Read", "Grep"])
        assert m.allowed_tools == ["Read", "Grep"]

    def test_allowed_tools_explicit_takes_precedence_over_tools(self) -> None:
        m = AgentManifest(
            name="reviewer",
            description="x",
            allowed_tools=["explicit"],
            tools=["alias-source"],
        )
        assert m.allowed_tools == ["explicit"]

    def test_unknown_fields_silently_ignored(self) -> None:
        m = AgentManifest(
            name="cursor-style",
            description="x",
            mode="subagent",
            paths=["src/**/*.tsx"],
            **{"disable-model-invocation": True},
        )
        assert m.name == "cursor-style"
        assert not hasattr(m, "mode")
        assert not hasattr(m, "paths")
        assert not hasattr(m, "disable-model-invocation")

    def test_optional_normative_fields_set(self) -> None:
        m = AgentManifest(
            name="full",
            description="x",
            model="anthropic/claude-opus-4-7",
            allowed_tools=["bash", "read"],
            max_turns=15,
            timeout_seconds=120.0,
        )
        assert m.model == "anthropic/claude-opus-4-7"
        assert m.allowed_tools == ["bash", "read"]
        assert m.max_turns == 15
        assert m.timeout_seconds == 120.0


class TestParseAgentMd:
    def test_parses_valid_minimum_manifest(self, tmp_path: Path) -> None:
        path = _write_agent_md(
            tmp_path,
            "oracle",
            dedent(
                """\
                ---
                name: oracle
                description: Deep reasoning specialist
                ---
                You are the oracle. Think step by step.
                """
            ),
        )
        m = parse_agent_md(path)
        assert m.name == "oracle"
        assert m.description == "Deep reasoning specialist"
        assert "Think step by step" in m.system_prompt

    def test_filename_mismatch_rejected(self, tmp_path: Path) -> None:
        path = _write_agent_md(
            tmp_path,
            "oracle",
            dedent(
                """\
                ---
                name: librarian
                description: x
                ---
                """
            ),
        )
        with pytest.raises(ValueError, match="does not match filename"):
            parse_agent_md(path)

    def test_no_frontmatter_raises_skill_parse_error(self, tmp_path: Path) -> None:
        path = _write_agent_md(tmp_path, "broken", "no frontmatter here\n")
        with pytest.raises(SkillParseError):
            parse_agent_md(path)

    def test_invalid_yaml_raises_value_error(self, tmp_path: Path) -> None:
        path = _write_agent_md(
            tmp_path,
            "broken-yaml",
            dedent(
                """\
                ---
                name: oracle
                description: "missing close quote
                ---
                """
            ),
        )
        with pytest.raises(ValueError, match="invalid YAML"):
            parse_agent_md(path)

    def test_cross_ecosystem_fields_dropped(self, tmp_path: Path) -> None:
        path = _write_agent_md(
            tmp_path,
            "claude-style",
            dedent(
                """\
                ---
                name: claude-style
                description: A persona with Claude Code frontmatter
                mode: subagent
                paths:
                  - "src/**/*.tsx"
                disable-model-invocation: true
                ---
                Body content.
                """
            ),
        )
        m = parse_agent_md(path)
        assert m.name == "claude-style"
        assert m.system_prompt == "Body content."

    def test_omit_toggles_default_false(self) -> None:
        m = AgentManifest(name="oracle", description="x")
        assert m.omit_memory_context is False
        assert m.omit_skills_catalog is False
        assert m.omit_working_memory is False
        assert m.omit_streaming_progress is False

    def test_omit_toggles_from_frontmatter(self, tmp_path: Path) -> None:
        path = _write_agent_md(
            tmp_path,
            "summarizer",
            dedent(
                """\
                ---
                name: summarizer
                description: Summarize content
                omit_memory_context: true
                omit_skills_catalog: true
                omit_working_memory: true
                omit_streaming_progress: true
                ---
                You are a summarizer.
                """
            ),
        )
        m = parse_agent_md(path)
        assert m.omit_memory_context is True
        assert m.omit_skills_catalog is True
        assert m.omit_working_memory is True
        assert m.omit_streaming_progress is True

    def test_omit_partial_toggles(self) -> None:
        m = AgentManifest(
            name="oracle", description="x", omit_memory_context=True
        )
        assert m.omit_memory_context is True
        assert m.omit_skills_catalog is False
        assert m.omit_working_memory is False
        assert m.omit_streaming_progress is False

    def test_omit_streaming_progress_is_independent(self) -> None:
        m = AgentManifest(
            name="oracle", description="x", omit_streaming_progress=True
        )
        assert m.omit_streaming_progress is True
        assert m.omit_memory_context is False
        assert m.omit_skills_catalog is False
        assert m.omit_working_memory is False

    def test_phase1_manifest_without_field_still_parses(self, tmp_path: Path) -> None:
        path = _write_agent_md(
            tmp_path,
            "phase1-style",
            dedent(
                """\
                ---
                name: phase1-style
                description: Old manifest from before Phase 2
                omit_memory_context: true
                ---
                You are an old-style manifest.
                """
            ),
        )
        m = parse_agent_md(path)
        assert m.omit_memory_context is True
        assert m.omit_streaming_progress is False
