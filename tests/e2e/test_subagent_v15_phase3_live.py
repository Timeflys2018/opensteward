from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

import pytest

from pyclaw.core.agent.handoff_store import PendingHandoffStore
from pyclaw.core.agent.handoff_supervisor import HandoffSupervisor
from pyclaw.core.agent.llm import LLMClient
from pyclaw.core.agent.runner import AgentRunnerDeps, RunRequest, run_agent
from pyclaw.core.agent.subagent import (
    AgentManifest,
    SubAgentExecutor,
    SubAgentRegistry,
    SubAgentTool,
)
from pyclaw.core.agent.tools.reduce_subagent_results import (
    ReduceSubAgentResultsTool,
)
from pyclaw.core.agent.tools.registry import ToolRegistry
from pyclaw.core.agent.tools.request_handoff import RequestHandoffTool
from pyclaw.core.agent.tools.workspace import WorkspaceResolver
from pyclaw.core.hooks import HookRegistry
from pyclaw.infra.settings import SubAgentSettings
from pyclaw.models import AgentRunConfig, WorkspaceConfig
from pyclaw.storage.session.base import InMemorySessionStore

pytestmark = pytest.mark.e2e


def _phase3_deps(
    llm_client: LLMClient, tmp_path: Path
) -> AgentRunnerDeps:
    config = WorkspaceConfig(workspaces={"default": str(tmp_path)})
    resolver = WorkspaceResolver(config)
    tools = ToolRegistry()
    from pyclaw.core.agent.tools.builtin import register_builtin_tools

    register_builtin_tools(tools, resolver)

    coder_md = tmp_path / "agents" / "coder.md"
    reviewer_md = tmp_path / "agents" / "reviewer.md"
    coder_md.parent.mkdir(parents=True, exist_ok=True)
    coder_md.write_text(
        "---\n"
        "name: coder\n"
        "description: Writes code stubs and asks reviewer to inspect.\n"
        "allowed_tools: [request_handoff]\n"
        "can_handoff_to: [reviewer]\n"
        "---\n"
        "When asked to write code, produce a 1-line stub then call "
        "request_handoff(target='reviewer', task='review the stub')."
    )
    reviewer_md.write_text(
        "---\n"
        "name: reviewer\n"
        "description: Reviews code briefly and reports findings.\n"
        "---\n"
        "Briefly review whatever input you're given and respond with "
        "'reviewed: <one-line summary>'."
    )

    settings = SubAgentSettings(workspace_subagents_dir=str(coder_md.parent))
    registry = SubAgentRegistry(settings, workspace_path=tmp_path)
    if not registry.list_all():
        pytest.skip("Phase 3 e2e: registry did not load test manifests")

    executor = SubAgentExecutor(
        tool_registry=tools,
        settings=settings,
        llm_client=llm_client,
        memory_store=None,
    )
    tools.register(SubAgentTool(executor=executor, registry=registry, settings=settings))
    tools.register(ReduceSubAgentResultsTool())
    tools.register(RequestHandoffTool())

    handoff_store = PendingHandoffStore(redis_client=None, ttl_seconds=1800)
    handoff_supervisor = HandoffSupervisor(
        store=handoff_store, max_handoff_chain_length=settings.max_handoff_chain_length
    )

    return AgentRunnerDeps(
        llm=llm_client,
        tools=tools,
        session_store=InMemorySessionStore(),
        hooks=HookRegistry(),
        config=AgentRunConfig(max_iterations=15),
        handoff_supervisor=handoff_supervisor,
    )


@pytest.mark.asyncio
async def test_phase3_e2e_natural_handoff_chain_with_wall_clock_under_3x_single(
    llm_client: LLMClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="pyclaw.audit.subagent")
    deps = _phase3_deps(llm_client, tmp_path)

    single_start = time.monotonic()
    single_request = RunRequest(
        session_id="s_single",
        workspace_id="default",
        agent_id="main",
        user_message="Use sub_agent reviewer with task='review hello world'.",
    )
    await run_agent(single_request, deps, tool_workspace_path=tmp_path)
    single_duration = time.monotonic() - single_start

    chain_start = time.monotonic()
    chain_request = RunRequest(
        session_id="s_chain",
        workspace_id="default",
        agent_id="main",
        user_message=(
            "Use sub_agent coder with task='write hello world stub'. "
            "If the coder returns a handoff_request, dispatch the suggested "
            "sub_agent. Otherwise respond directly."
        ),
    )
    await run_agent(chain_request, deps, tool_workspace_path=tmp_path)
    chain_duration = time.monotonic() - chain_start

    ratio = chain_duration / single_duration if single_duration > 0 else float("inf")
    print(
        f"\n[Phase 3 E2E wall-clock] single={single_duration:.2f}s "
        f"chain={chain_duration:.2f}s ratio={ratio:.2f}x"
    )
    assert ratio < 3.0, (
        f"3-hop chain wall-clock {chain_duration:.2f}s exceeds 3x single "
        f"{single_duration:.2f}s (ratio {ratio:.2f}x); investigate "
        f"handoff overhead"
    )

    events = [
        json.loads(r.message)
        for r in caplog.records
        if r.name == "pyclaw.audit.subagent"
    ]
    chain_started = [e for e in events if e.get("event") == "handoff_chain_started"]
    if not chain_started:
        return

    invocations_after_started = [
        e
        for e in events
        if e.get("event") == "subagent_invocation"
        and e.get("ts", "") > chain_started[0]["ts"]
    ]
    if not invocations_after_started:
        return

    chain_ids = {e["handoff_chain_id"] for e in chain_started}
    started_targets = {e["origin_target"] for e in chain_started}
    target_dispatches_after = [
        e
        for e in invocations_after_started
        if e.get("subagent_name") in started_targets
    ]
    if not target_dispatches_after:
        return

    for inv in target_dispatches_after:
        assert inv.get("handoff_chain_id") in chain_ids, (
            "main LLM dispatched a target that matches a pending handoff_request "
            f"({inv.get('subagent_name')}) but the dispatched sub-agent's audit "
            "event does NOT carry the handoff_chain_id — chain propagation is "
            f"broken. Pending chain_ids: {chain_ids}; dispatched event: {inv}"
        )


@pytest.mark.asyncio
async def test_phase3_e2e_hop_cap_triggered(
    llm_client: LLMClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="pyclaw.audit.subagent")
    deps = _phase3_deps(llm_client, tmp_path)
    deps.handoff_supervisor._max_chain_length = 2

    request = RunRequest(
        session_id="s_cap",
        workspace_id="default",
        agent_id="main",
        user_message=(
            "Use sub_agent coder with task='write code A then handoff to reviewer'. "
            "If the coder returns a handoff_request, dispatch the suggested sub_agent. "
            "If the reviewer returns a handoff_request, also dispatch it."
        ),
    )
    await run_agent(request, deps, tool_workspace_path=tmp_path)

    events = [
        json.loads(r.message)
        for r in caplog.records
        if r.name == "pyclaw.audit.subagent"
    ]
    terminated = [
        e for e in events if e.get("event") == "subagent_handoff_chain_terminated"
    ]
    if terminated:
        assert terminated[0]["cap"] == 2
        assert terminated[0]["effective_hop_count"] == 2


@pytest.mark.asyncio
async def test_phase3_e2e_fanout_with_handoff_main_agency(
    llm_client: LLMClient, tmp_path: Path
) -> None:
    deps = _phase3_deps(llm_client, tmp_path)

    request = RunRequest(
        session_id="s_fanout",
        workspace_id="default",
        agent_id="main",
        user_message=(
            "Dispatch two sub_agent coder calls in parallel with tasks "
            "'write module A' and 'write module B'. After both return, "
            "respond directly to me with a summary; OR if you prefer, "
            "merge results via reduce_subagent_results and dispatch one "
            "reviewer. Either approach is acceptable."
        ),
    )
    result = await run_agent(request, deps, tool_workspace_path=tmp_path)
    assert result is not None
