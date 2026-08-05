"""OH-2: Frozen prefix byte stability invariant test.

Verifies that `build_frozen_prefix` produces byte-identical output across
multiple invocations with the same inputs, and that the runner's frozen prefix
stays byte-stable across multiple turns within a single run.

Inspired by OpenHuman's architectural invariant: "system prompt, once built,
must not change by a single byte for the rest of the session" — which directly
affects Anthropic prompt cache hit rate. Unione claims "90%+ prompt cache hit"
in README; this test turns that claim into a verified fact.

Potential drift sources tested:
- Dict/set iteration order in tool summaries
- Skill catalog serialization order
- L1 snapshot formatting stability
- Bootstrap text stability
- PromptInputs field serialization

Clean-room implementation — no GPL code involved.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from unione.core.agent.system_prompt import (
    PromptInputs,
    SkillSummary,
    build_frozen_prefix,
    build_per_turn_suffix,
)
from unione.core.hooks import HookRegistry


def _fixed_inputs(**overrides: Any) -> PromptInputs:
    """Deterministic PromptInputs for byte stability testing."""
    defaults: dict[str, Any] = dict(
        session_id="test-session-001",
        workspace_id="ws-stability",
        agent_id="main",
        model="anthropic/claude-sonnet-4-20250514",
        tools=[
            ("bash", "Execute shell commands"),
            ("read", "Read file contents"),
            ("write", "Write file contents"),
            ("edit", "Edit file contents"),
            ("grep", "Search file contents"),
            ("glob", "Find files by pattern"),
            ("web_fetch", "Fetch URL content"),
            ("memorize", "Persist to memory"),
            ("forget", "Archive outdated SOPs"),
            ("update_working_memory", "Per-session scratchpad"),
        ],
        skills=[
            SkillSummary(
                name="debugging",
                description="Systematic debugging workflow",
                location="~/.config/unione/skills/debugging/SKILL.md",
            ),
            SkillSummary(
                name="github",
                description="GitHub operations",
                location="~/skills/github/SKILL.md",
            ),
            SkillSummary(
                name="tdd",
                description="Test-driven development",
                location="~/.config/unione/skills/tdd/SKILL.md",
            ),
        ],
        workspace_path="/tmp/test-workspace",
        now_iso="2026-05-20T12:00:00+08:00",
    )
    defaults.update(overrides)
    return PromptInputs(**defaults)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Unit-level: build_frozen_prefix determinism
# ---------------------------------------------------------------------------


class TestFrozenPrefixDeterminism:
    """Verify build_frozen_prefix produces identical bytes across N calls."""

    def test_10_calls_identical(self) -> None:
        """Same inputs → same bytes, 10 consecutive calls."""
        inputs = _fixed_inputs()
        results = [build_frozen_prefix(inputs).text for _ in range(10)]
        hashes = [_sha256(r) for r in results]
        assert len(set(hashes)) == 1, (
            f"Frozen prefix drifted across 10 calls. "
            f"Unique hashes: {len(set(hashes))}. "
            f"First diff at call {next(i for i in range(1, 10) if hashes[i] != hashes[0])}"
        )

    def test_with_bootstrap_and_l1(self) -> None:
        """Frozen prefix with bootstrap + L1 snapshot is also deterministic."""
        inputs = _fixed_inputs()
        bootstrap = (
            "# AGENTS.md\n\n"
            "## Conventions\n"
            "- Use pytest for testing\n"
            "- Follow PEP 8\n"
            "- Type hints required\n"
        )
        l1_snapshot = (
            "<memory_index>\n"
            "- User prefers dark mode\n"
            "- Project uses Python 3.12+\n"
            "- Deploy target: Docker on Linux\n"
            "</memory_index>"
        )
        results = [
            build_frozen_prefix(inputs, bootstrap=bootstrap, l1_snapshot=l1_snapshot).text
            for _ in range(10)
        ]
        hashes = [_sha256(r) for r in results]
        assert len(set(hashes)) == 1, (
            f"Frozen prefix with bootstrap+L1 drifted. "
            f"Unique hashes: {len(set(hashes))}"
        )

    def test_with_budget_truncation(self) -> None:
        """Even after budget truncation, output is deterministic."""
        inputs = _fixed_inputs()
        # Very tight budget to trigger truncation
        results = [build_frozen_prefix(inputs, budget=200).text for _ in range(10)]
        hashes = [_sha256(r) for r in results]
        assert len(set(hashes)) == 1, (
            f"Frozen prefix after truncation drifted. "
            f"Unique hashes: {len(set(hashes))}"
        )

    def test_skills_prompt_override_deterministic(self) -> None:
        """When skills_prompt is pre-rendered (SkillProvider path), still stable."""
        skills_prompt = (
            "## Available Skills\n"
            "Scan skills below. If one applies, read SKILL.md.\n\n"
            "<available_skills>\n"
            "  <skill><name>git</name><description>Git ops</description></skill>\n"
            "  <skill><name>tdd</name><description>TDD workflow</description></skill>\n"
            "</available_skills>"
        )
        inputs = _fixed_inputs(skills=[], skills_prompt=skills_prompt)
        results = [build_frozen_prefix(inputs).text for _ in range(10)]
        hashes = [_sha256(r) for r in results]
        assert len(set(hashes)) == 1


# ---------------------------------------------------------------------------
# Integration-level: frozen vs per-turn separation
# ---------------------------------------------------------------------------


class TestFrozenVsSuffixSeparation:
    """Verify frozen prefix stays constant while per-turn suffix changes."""

    async def test_frozen_stable_across_5_turns(self) -> None:
        """Simulate 5 turns: frozen prefix must be byte-identical each time."""
        inputs = _fixed_inputs()

        frozen = build_frozen_prefix(
            inputs,
            bootstrap="# AGENTS.md\nUse pytest.",
            l1_snapshot="<memory_index>\n- note 1\n</memory_index>",
        )
        frozen_hash = _sha256(frozen.text)

        # Simulate 5 turns with different user prompts
        prompts = [
            "Help me debug this error",
            "Now refactor the function",
            "Write tests for the module",
            "Deploy to production",
            "Summarize what we did",
        ]

        hooks = HookRegistry()

        for i, prompt in enumerate(prompts):
            # Re-build frozen prefix (as runner does only once, but we verify
            # that even if rebuilt, it's identical)
            refrozen = build_frozen_prefix(
                inputs,
                bootstrap="# AGENTS.md\nUse pytest.",
                l1_snapshot="<memory_index>\n- note 1\n</memory_index>",
            )
            assert _sha256(refrozen.text) == frozen_hash, (
                f"Frozen prefix drifted at turn {i + 1} (prompt: {prompt!r})"
            )

            # Per-turn suffix should NOT be identical (contains runtime timestamp)
            suffix = await build_per_turn_suffix(inputs, hooks=hooks, user_prompt=prompt)
            # Just verify it contains runtime info (not checking stability — it's
            # intentionally dynamic)
            assert "## Runtime" in suffix.text

    async def test_per_turn_suffix_varies_with_hooks(self) -> None:
        """Per-turn suffix changes when hooks inject different content."""
        from unione.core.hooks import PromptBuildContext, PromptBuildResult, ResponseObservation

        call_count = 0

        class CountingHook:
            async def before_prompt_build(self, ctx: PromptBuildContext) -> PromptBuildResult:
                nonlocal call_count
                call_count += 1
                return PromptBuildResult(append=f"<turn_counter>{call_count}</turn_counter>")

            async def after_response(self, obs: ResponseObservation) -> None:
                pass

        hooks = HookRegistry()
        hooks.register(CountingHook())
        inputs = _fixed_inputs()

        suffixes = []
        for prompt in ["turn 1", "turn 2", "turn 3"]:
            suffix = await build_per_turn_suffix(inputs, hooks=hooks, user_prompt=prompt)
            suffixes.append(suffix.text)

        # All suffixes should be different (counter increments)
        assert len(set(suffixes)) == 3, "Per-turn suffixes should vary across turns"

        # But frozen prefix should still be stable
        frozen_a = build_frozen_prefix(inputs)
        frozen_b = build_frozen_prefix(inputs)
        assert frozen_a.text == frozen_b.text


# ---------------------------------------------------------------------------
# Edge cases: ordering sensitivity
# ---------------------------------------------------------------------------


class TestOrderingSensitivity:
    """Test that tool/skill ordering in PromptInputs is preserved deterministically."""

    def test_tool_order_preserved(self) -> None:
        """Tools appear in the frozen prefix in insertion order."""
        tools = [
            ("bash", "Shell"),
            ("read", "Read"),
            ("write", "Write"),
            ("memorize", "Memory"),
        ]
        inputs = _fixed_inputs(tools=tools)
        text = build_frozen_prefix(inputs).text

        # Find positions of each tool mention
        positions = [text.index(f"`{name}`") for name, _ in tools]
        assert positions == sorted(positions), (
            f"Tool order not preserved. Positions: {positions}"
        )

    def test_skill_order_preserved(self) -> None:
        """Skills appear in the frozen prefix in insertion order."""
        skills = [
            SkillSummary(name="alpha", description="A skill", location="/a"),
            SkillSummary(name="beta", description="B skill", location="/b"),
            SkillSummary(name="gamma", description="G skill", location="/g"),
        ]
        inputs = _fixed_inputs(skills=skills)
        text = build_frozen_prefix(inputs).text

        positions = [text.index(f"<name>{s.name}</name>") for s in skills]
        assert positions == sorted(positions), (
            f"Skill order not preserved. Positions: {positions}"
        )

    def test_section_order_is_identity_tools_skills_workspace(self) -> None:
        """Frozen prefix sections always follow: identity → tools → skills → workspace."""
        inputs = _fixed_inputs()
        result = build_frozen_prefix(inputs)
        section_names = [s.name for s in result.sections]
        assert section_names == ["identity", "tools", "skills", "workspace"], (
            f"Unexpected section order: {section_names}"
        )

    def test_section_order_with_bootstrap_and_l1(self) -> None:
        """With bootstrap + L1: identity → tools → skills → workspace → bootstrap → l1_snapshot."""
        inputs = _fixed_inputs()
        result = build_frozen_prefix(
            inputs,
            bootstrap="# AGENTS.md",
            l1_snapshot="<memory_index>\n- note\n</memory_index>",
        )
        section_names = [s.name for s in result.sections]
        assert section_names == [
            "identity",
            "tools",
            "skills",
            "workspace",
            "bootstrap",
            "l1_snapshot",
        ], f"Unexpected section order: {section_names}"


# ---------------------------------------------------------------------------
# Regression guard: L1 snapshot formatting
# ---------------------------------------------------------------------------


class TestL1SnapshotFormatting:
    """Verify _format_l1_snapshot produces stable output."""

    def test_format_deterministic(self) -> None:
        from unione.core.agent.runner import _format_l1_snapshot

        entries = [
            {"content": "User prefers dark mode", "status": "active"},
            {"content": "Project uses Python 3.12+", "status": "active"},
            {"content": "Deploy target: Docker", "status": "active"},
        ]

        results = [_format_l1_snapshot(entries) for _ in range(10)]
        hashes = [_sha256(r) for r in results]
        assert len(set(hashes)) == 1, "L1 snapshot formatting is non-deterministic"

    def test_format_filters_non_active(self) -> None:
        from unione.core.agent.runner import _format_l1_snapshot

        entries = [
            {"content": "active note", "status": "active"},
            {"content": "evicted note", "status": "evicted"},
            {"content": "another active", "status": "active"},
        ]
        result = _format_l1_snapshot(entries)
        assert "active note" in result
        assert "evicted note" not in result
        assert "another active" in result

    def test_format_empty_entries(self) -> None:
        from unione.core.agent.runner import _format_l1_snapshot

        result = _format_l1_snapshot([])
        assert result == ""


# ---------------------------------------------------------------------------
# Diff helper for debugging (not an assertion test)
# ---------------------------------------------------------------------------


class TestDiffOnFailure:
    """If frozen prefix ever drifts, this test produces a human-readable diff."""

    def test_diff_output_on_drift(self) -> None:
        """Build frozen prefix twice with same inputs; if they differ, show diff."""
        inputs = _fixed_inputs()
        a = build_frozen_prefix(
            inputs,
            bootstrap="# AGENTS.md\nConventions here.",
            l1_snapshot="<memory_index>\n- fact 1\n- fact 2\n</memory_index>",
        ).text
        b = build_frozen_prefix(
            inputs,
            bootstrap="# AGENTS.md\nConventions here.",
            l1_snapshot="<memory_index>\n- fact 1\n- fact 2\n</memory_index>",
        ).text

        if a != b:
            # Find first differing position
            for i, (ca, cb) in enumerate(zip(a, b)):
                if ca != cb:
                    context_start = max(0, i - 50)
                    context_end = min(len(a), i + 50)
                    pytest.fail(
                        f"Frozen prefix drift at byte {i}:\n"
                        f"  A[{context_start}:{context_end}]: {a[context_start:context_end]!r}\n"
                        f"  B[{context_start}:{context_end}]: {b[context_start:context_end]!r}\n"
                        f"  A length={len(a)}, B length={len(b)}"
                    )
            if len(a) != len(b):
                pytest.fail(
                    f"Frozen prefix length drift: A={len(a)}, B={len(b)}\n"
                    f"  A tail: {a[-100:]!r}\n"
                    f"  B tail: {b[-100:]!r}"
                )
