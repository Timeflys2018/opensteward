"""Phase 1 E2E: real-LLM verification of fan-out + reducer + sequential discrimination.

Requires ``UNIONE_LLM_API_KEY`` (auto-skipped otherwise via conftest.py).

These tests verify the **integration of the runtime fan-out path with a real
LLM** — the only place where Acceptance Criterion 5 ("smoke wall-clock < 1.5×
single-task") is testable. The unit and integration tests use mocked LLMs
which trivially honor ``asyncio.gather`` concurrency; only a real LLM API
client may serialize requests across a single connection.

Per the change's Acceptance Criterion 5: if smoke wall-clock >= 1.5× single-task
time, document in the ship report and flag F6 (LLM client pool) for V2 — but
proceed with ship (functional correctness is unblocked).
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from unione.core.agent.llm import LLMClient
from unione.core.agent.subagent import (
    AgentManifest,
    SubAgentExecutor,
    SubAgentRegistry,
    SubAgentTool,
)
from unione.core.agent.tools.reduce_subagent_results import (
    ReduceSubAgentResultsTool,
)
from unione.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from unione.infra.settings import SubAgentSettings


def _make_persona_md(tmp_path: Path, name: str, description: str) -> None:
    md = tmp_path / "agents" / f"{name}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(
        f"---\nname: {name}\ndescription: {description}\nmax_turns: 3\ntimeout_seconds: 30\n---\nAnswer concisely.",
        encoding="utf-8",
    )


def _build_runtime(
    tmp_path: Path, llm_client: LLMClient, persona_name: str = "oracle"
) -> tuple[ToolRegistry, ToolContext]:
    _make_persona_md(tmp_path, persona_name, "A reasoning specialist that answers concisely.")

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
    tools.register(ReduceSubAgentResultsTool())

    ctx = ToolContext(
        workspace_id="ws_e2e",
        workspace_path=tmp_path,
        session_id="ses_e2e_phase1",
        abort=asyncio.Event(),
        extras={"permission_tier": "yolo"},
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
async def test_phase1_fanout_wall_clock_under_1_5x_single_task(
    llm_client: LLMClient, tmp_path: Path
) -> None:
    """Acceptance Criterion 5: 3 parallel sub_agent calls MUST run with wall-clock < 1.5× single-task time.

    Measures (a) one sub-agent task duration, then (b) 3 parallel sub-agent
    durations. If 3-parallel takes >= 1.5× one-task time, the LLM client is
    serializing across requests — flag F6 (V2 LLM client pool) for follow-up
    but proceed with ship per AC5 fallback clause.
    """
    tools, ctx = _build_runtime(tmp_path, llm_client)

    single_call = _build_subagent_call("What is 2+2? Just answer the number.", "c0")
    start_single = time.monotonic()
    single_result = await execute_tool_calls(tools, [single_call], ctx)
    single_duration = time.monotonic() - start_single
    assert len(single_result) == 1
    assert not single_result[0].is_error
    assert "4" in single_result[0].content[0].text

    parallel_calls = [
        _build_subagent_call("What is 2+2? Just answer the number.", "c1"),
        _build_subagent_call("What is 3+3? Just answer the number.", "c2"),
        _build_subagent_call("What is 5+5? Just answer the number.", "c3"),
    ]
    start_parallel = time.monotonic()
    parallel_results = await execute_tool_calls(tools, parallel_calls, ctx)
    parallel_duration = time.monotonic() - start_parallel

    assert len(parallel_results) == 3
    for r in parallel_results:
        assert not r.is_error, (
            f"sub-agent failed: {r.content[0].text!r}"
        )

    ratio = parallel_duration / single_duration if single_duration > 0 else float("inf")
    print(
        f"\n[Phase 1 E2E wall-clock] single={single_duration:.2f}s "
        f"parallel-3={parallel_duration:.2f}s ratio={ratio:.2f}x"
    )
    assert ratio < 1.5, (
        f"Acceptance Criterion 5 violated: 3-parallel wall-clock {parallel_duration:.2f}s "
        f"is {ratio:.2f}× single-task wall-clock {single_duration:.2f}s "
        f"(>= 1.5× threshold). LLM client may be serializing — flag F6 for V2."
    )


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_phase1_fanout_audit_batch_id_emitted(
    llm_client: LLMClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Real-LLM end-to-end: 3 parallel sub_agent calls MUST emit 3 audit events sharing one progress_batch_id."""
    import json
    import logging

    tools, ctx = _build_runtime(tmp_path, llm_client)

    parallel_calls = [
        _build_subagent_call("Say 'one'.", "c1"),
        _build_subagent_call("Say 'two'.", "c2"),
        _build_subagent_call("Say 'three'.", "c3"),
    ]

    with caplog.at_level(logging.INFO, logger="unione.audit.subagent"):
        results = await execute_tool_calls(tools, parallel_calls, ctx)

    assert len(results) == 3
    audit_records = [
        r for r in caplog.records if r.name == "unione.audit.subagent"
    ]
    invocation_records = [
        r for r in audit_records if "subagent_invocation" in r.getMessage()
    ]
    assert len(invocation_records) == 3
    batch_ids = set()
    for record in invocation_records:
        payload = json.loads(record.getMessage())
        assert "progress_batch_id" in payload
        batch_ids.add(payload["progress_batch_id"])
    assert len(batch_ids) == 1, "all 3 spawns MUST share ONE progress_batch_id"


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_phase1_reducer_concat_real_llm(
    llm_client: LLMClient, tmp_path: Path
) -> None:
    """Real-LLM end-to-end: fan out 3 sub_agents, then call reduce_subagent_results(strategy='concat'), verify merged output contains all answers."""
    import json

    tools, ctx = _build_runtime(tmp_path, llm_client)

    parallel_calls = [
        _build_subagent_call("Say only the word ALPHA.", "c1"),
        _build_subagent_call("Say only the word BETA.", "c2"),
        _build_subagent_call("Say only the word GAMMA.", "c3"),
    ]
    fanout_results = await execute_tool_calls(tools, parallel_calls, ctx)

    reduce_call = {
        "id": "reduce-1",
        "function": {
            "name": "reduce_subagent_results",
            "arguments": json.dumps(
                {
                    "strategy": "concat",
                    "results": [r.content[0].text for r in fanout_results],
                }
            ),
        },
    }
    reduce_results = await execute_tool_calls(tools, [reduce_call], ctx)
    assert len(reduce_results) == 1
    merged = reduce_results[0].content[0].text
    assert "ALPHA" in merged.upper()
    assert "BETA" in merged.upper()
    assert "GAMMA" in merged.upper()
    assert "\n\n---\n\n" in merged
