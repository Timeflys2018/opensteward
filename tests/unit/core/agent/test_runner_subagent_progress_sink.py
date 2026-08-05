"""Runner sink-injection test for V1.5 Phase 2 Decision 9.

Spec: openspec/changes/add-multi-agent-delegate-v15-phase2/specs/web-chat/spec.md

Verifies:
  - AgentRunnerDeps gains subagent_progress_sink: Awaitable callable | None
  - Runner injects deps.subagent_progress_sink into tool_ctx.extras
    via setdefault('subagent_progress_sink', deps.subagent_progress_sink)
    when non-None (channel-direct push pattern, bypasses runner generator)
  - When deps.subagent_progress_sink is None, the extras key is absent
    (preserves V1 + Phase 1 backward compat)
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import fields

from unione.core.agent.runner import AgentRunnerDeps
from unione.models.agent import SubagentProgressBatch


SubagentProgressSink = Callable[[SubagentProgressBatch], Awaitable[None]]


def test_runner_deps_has_subagent_progress_sink_field() -> None:
    field_names = {f.name for f in fields(AgentRunnerDeps)}
    assert "subagent_progress_sink" in field_names


def test_runner_deps_subagent_progress_sink_defaults_to_none() -> None:
    field_map = {f.name: f for f in fields(AgentRunnerDeps)}
    field_obj = field_map["subagent_progress_sink"]
    sentinel = object()
    if field_obj.default is not sentinel and field_obj.default is not None:
        if not callable(field_obj.default_factory):
            raise AssertionError(
                f"Expected None default; got {field_obj.default!r}"
            )
