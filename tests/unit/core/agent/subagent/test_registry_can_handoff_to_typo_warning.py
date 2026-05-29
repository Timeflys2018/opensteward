from __future__ import annotations

import logging
from pathlib import Path

import pytest

from pyclaw.core.agent.subagent.registry import SubAgentRegistry
from pyclaw.infra.settings import SubAgentSettings


def _write_manifest(
    path: Path, *, name: str, can_handoff_to: list[str] | None = None
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = ["---", f"name: {name}", f'description: "Agent {name}"']
    if can_handoff_to is not None:
        rendered = "[" + ", ".join(can_handoff_to) + "]"
        body.append(f"can_handoff_to: {rendered}")
        body.append("allowed_tools: [request_handoff]")
    body.append("---")
    body.append(f"You are {name}.")
    path.write_text("\n".join(body) + "\n")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return tmp_path


def _settings(workspace: Path) -> SubAgentSettings:
    return SubAgentSettings(
        workspace_subagents_dir="agents",
        personal_subagents_dir=str(workspace / ".no-personal"),
        managed_subagents_dir=str(workspace / ".no-managed"),
    )


class TestRegistryCanHandoffToTypoWarning:
    def test_typo_warning_with_did_you_mean_suggestion(
        self, workspace: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        _write_manifest(
            workspace / "agents" / "coder.md",
            name="coder",
            can_handoff_to=["reviwer"],
        )
        _write_manifest(workspace / "agents" / "reviewer.md", name="reviewer")
        caplog.set_level(logging.WARNING, logger="pyclaw.core.agent.subagent.registry")
        registry = SubAgentRegistry(_settings(workspace), workspace)
        assert {m.name for m in registry.list_all()} == {"coder", "reviewer"}
        warnings = [r.message for r in caplog.records if r.levelno == logging.WARNING]
        matching = [
            w
            for w in warnings
            if "reviwer" in w and "reviewer" in w and "Did you mean" in w
        ]
        assert matching, f"expected typo warning with suggestion; got {warnings!r}"

    def test_no_warning_when_target_registered(
        self, workspace: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        _write_manifest(
            workspace / "agents" / "coder.md",
            name="coder",
            can_handoff_to=["reviewer"],
        )
        _write_manifest(workspace / "agents" / "reviewer.md", name="reviewer")
        caplog.set_level(logging.WARNING, logger="pyclaw.core.agent.subagent.registry")
        SubAgentRegistry(_settings(workspace), workspace)
        warnings = [r.message for r in caplog.records if r.levelno == logging.WARNING]
        assert not any(
            "can_handoff_to" in w and "reviewer" in w for w in warnings
        ), warnings

    def test_warning_without_suggestion_when_distance_above_2(
        self, workspace: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        _write_manifest(
            workspace / "agents" / "coder.md",
            name="coder",
            can_handoff_to=["totally-unknown-agent"],
        )
        _write_manifest(workspace / "agents" / "reviewer.md", name="reviewer")
        caplog.set_level(logging.WARNING, logger="pyclaw.core.agent.subagent.registry")
        SubAgentRegistry(_settings(workspace), workspace)
        warnings = [r.message for r in caplog.records if r.levelno == logging.WARNING]
        matching = [w for w in warnings if "totally-unknown-agent" in w]
        assert matching
        assert all("Did you mean" not in w for w in matching)
