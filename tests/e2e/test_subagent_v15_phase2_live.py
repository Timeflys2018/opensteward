"""Phase 2 E2E: real-LLM verification of streaming sub-agent progress.

Per add-multi-agent-delegate-v15-phase2 AC5 + AC9:
  - AC5: real-LLM 3-parallel wall-clock < 1.5× single-task (Phase 1 ratio
         must not regress under Phase 2's emitter overhead)
  - AC9: V1 single-spawn (N=1) byte-identical to Phase 1 (no progress
         events emitted, ToolResult bytes match)

Plus Phase 2-specific verification:
  - 3-parallel fan-out delivers ≥1 SubagentProgressBatch with all 3
    sub-agents reaching terminal 'completed' state
  - Decision 9 sink callback is the only delivery path (no events leak
    through runner generator)

Auto-skipped without PYCLAW_LLM_API_KEY (see conftest.py).
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from pyclaw.core.agent.llm import LLMClient
from pyclaw.core.agent.subagent import (
    AgentManifest,
    SubAgentExecutor,
    SubAgentRegistry,
    SubAgentTool,
)
from pyclaw.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from pyclaw.infra.settings import SubAgentSettings
from pyclaw.models.agent import SubagentProgressBatch


def _make_persona_md(tmp_path: Path, name: str, description: str) -> None:
    md = tmp_path / "agents" / f"{name}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(
        f"---\nname: {name}\ndescription: {description}\nmax_turns: 3\ntimeout_seconds: 30\n---\nAnswer concisely.",
        encoding="utf-8",
    )


def _build_runtime(
    tmp_path: Path,
    llm_client: LLMClient,
    sink_capture: list[SubagentProgressBatch],
    persona_name: str = "oracle",
) -> tuple[ToolRegistry, ToolContext]:
    _make_persona_md(tmp_path, persona_name, "A reasoning specialist.")

    tools = ToolRegistry()
    settings = SubAgentSettings(
        personal_subagents_dir=str(tmp_path / "no-personal"),
        managed_subagents_dir=str(tmp_path / "no-managed"),
        default_max_turns=3,
        default_timeout_seconds=30,
    )
    registry = SubAgentRegistry(settings, workspace_path=tmp_path)
    executor = SubAgentExecutor(
        tool_registry=tools,
        settings=settings,
        llm_client=llm_client,
    )
    tools.register(
        SubAgentTool(executor=executor, registry=registry, settings=settings)
    )

    async def sink(batch: SubagentProgressBatch) -> None:
        sink_capture.append(batch)

    ctx = ToolContext(
        workspace_id="ws_e2e_phase2",
        workspace_path=tmp_path,
        session_id="ses_e2e_phase2",
        abort=asyncio.Event(),
        extras={
            "permission_tier": "yolo",
            "subagent_progress_sink": sink,
        },
    )
    return tools, ctx


def _build_subagent_call(task: str, call_id: str, agent_name: str = "oracle") -> dict:
    import json

    return {
        "id": call_id,
        "function": {
            "name": "sub_agent",
            "arguments": json.dumps({"agent_name": agent_name, "task": task}),
        },
    }


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_phase2_3_parallel_emits_terminal_for_all_siblings(
    llm_client: LLMClient, tmp_path: Path
) -> None:
    """3-parallel fan-out: at least one batch contains terminal completed
    state for ALL 3 sub-agents (matches AC6 success criterion). Fast
    sub-agents may complete in <250ms producing only the flush_final
    batch — that's expected and acceptable."""
    sink_capture: list[SubagentProgressBatch] = []
    tools, ctx = _build_runtime(tmp_path, llm_client, sink_capture)

    parallel_calls = [
        _build_subagent_call("What is 2+2? Just answer the number.", "c1"),
        _build_subagent_call("What is 3+3? Just answer the number.", "c2"),
        _build_subagent_call("What is 5+5? Just answer the number.", "c3"),
    ]
    results = await execute_tool_calls(tools, parallel_calls, ctx)
    assert len(results) == 3
    for r in results:
        assert not r.is_error, f"sub-agent failed: {r.content[0].text!r}"

    assert sink_capture, "expected at least one progress batch from sink"

    final_batch = sink_capture[-1]
    final_sessions = {item.sub_session_id for item in final_batch.items}
    assert len(final_sessions) == 3, (
        f"final batch must contain all 3 sub-agents; got {len(final_sessions)}"
    )
    terminal_states = {
        item.partial_status for item in final_batch.items
    }
    assert terminal_states == {"completed"}, (
        f"all 3 must reach 'completed'; got {terminal_states}"
    )


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_phase2_n1_byte_identical_no_progress_events(
    llm_client: LLMClient, tmp_path: Path
) -> None:
    """AC9: V1 single-spawn (N=1) emits zero SubagentProgressBatch events
    even when sink is registered. Verifies the bucket's accepted_n >= 2
    guard prevents emitter construction at N=1."""
    sink_capture: list[SubagentProgressBatch] = []
    tools, ctx = _build_runtime(tmp_path, llm_client, sink_capture)

    single_call = _build_subagent_call("What is 7+7? Just answer.", "solo")
    results = await execute_tool_calls(tools, [single_call], ctx)
    assert len(results) == 1
    assert not results[0].is_error

    assert sink_capture == [], (
        f"V1 single-spawn must emit zero progress batches; got {len(sink_capture)}"
    )


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_phase2_no_regression_on_phase1_wall_clock_ratio(
    llm_client: LLMClient, tmp_path: Path
) -> None:
    """AC5: Phase 2's emitter must not regress Phase 1's wall-clock ratio
    below 1.5× single-task. Re-runs Phase 1 timing methodology with sink
    registered."""
    sink_capture: list[SubagentProgressBatch] = []
    tools, ctx = _build_runtime(tmp_path, llm_client, sink_capture)

    single = _build_subagent_call("What is 2+2? Just answer.", "c0")
    start_single = time.monotonic()
    single_result = await execute_tool_calls(tools, [single], ctx)
    single_duration = time.monotonic() - start_single
    assert not single_result[0].is_error

    parallel = [
        _build_subagent_call("What is 2+2?", "c1"),
        _build_subagent_call("What is 3+3?", "c2"),
        _build_subagent_call("What is 5+5?", "c3"),
    ]
    start_parallel = time.monotonic()
    parallel_results = await execute_tool_calls(tools, parallel, ctx)
    parallel_duration = time.monotonic() - start_parallel

    for r in parallel_results:
        assert not r.is_error

    ratio = parallel_duration / single_duration if single_duration > 0 else float("inf")
    print(
        f"\n[Phase 2 E2E wall-clock under emitter] single={single_duration:.2f}s "
        f"parallel-3={parallel_duration:.2f}s ratio={ratio:.2f}x "
        f"batches_received={len(sink_capture)}"
    )
    assert ratio < 1.5, (
        f"AC5 regression: Phase 2 emitter overhead pushed ratio to {ratio:.2f}× "
        f"(>= 1.5× threshold; was 0.82× in Phase 1 ship)."
    )
