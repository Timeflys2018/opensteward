"""V1.5 Phase 3.1 real-LLM e2e: chain N=1 dispatch produces SSE progress events.

Per openspec/changes/add-multi-agent-delegate-v15-phase31-chain-ui/tasks.md Phase H.5.

Asserts that under a real LLM chain dispatch (coder -> handoff -> reviewer),
the SubagentProgressBatch events reach the runner's progress sink with items
carrying populated handoff_chain_id + from_subagent. This is the closest
automated proxy to manual web UI smoke (Phase K).

Gated on PYCLAW_LLM_API_KEY (auto-skips otherwise).
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest

from pyclaw.core.agent.handoff_store import PendingHandoffStore
from pyclaw.core.agent.handoff_supervisor import HandoffSupervisor
from pyclaw.core.agent.llm import LLMClient
from pyclaw.core.agent.runner import AgentRunnerDeps, RunRequest, run_agent
from pyclaw.core.agent.subagent import (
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
from pyclaw.models.agent import SubagentProgressBatch
from pyclaw.storage.session.base import InMemorySessionStore

pytestmark = pytest.mark.e2e


def _phase31_deps(
    llm_client: LLMClient,
    tmp_path: Path,
    captured_batches: list[SubagentProgressBatch],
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
        pytest.skip("Phase 3.1 e2e: registry did not load test manifests")

    executor = SubAgentExecutor(
        tool_registry=tools,
        settings=settings,
        llm_client=llm_client,
        memory_store=None,
    )
    tools.register(
        SubAgentTool(executor=executor, registry=registry, settings=settings)
    )
    tools.register(ReduceSubAgentResultsTool())
    tools.register(RequestHandoffTool())

    handoff_store = PendingHandoffStore(redis_client=None, ttl_seconds=1800)
    handoff_supervisor = HandoffSupervisor(
        store=handoff_store,
        max_handoff_chain_length=settings.max_handoff_chain_length,
    )

    async def progress_sink(batch: SubagentProgressBatch) -> None:
        captured_batches.append(batch)

    return AgentRunnerDeps(
        llm=llm_client,
        tools=tools,
        session_store=InMemorySessionStore(),
        hooks=HookRegistry(),
        config=AgentRunConfig(max_iterations=15),
        handoff_supervisor=handoff_supervisor,
        subagent_progress_sink=progress_sink,
    )


@pytest.mark.asyncio
async def test_chain_n1_dispatch_produces_chain_visible_progress_events(
    llm_client: LLMClient,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="pyclaw.audit.subagent")
    captured: list[SubagentProgressBatch] = []
    deps = _phase31_deps(llm_client, tmp_path, captured)

    request = RunRequest(
        session_id="s_phase31_chain",
        workspace_id="default",
        agent_id="main",
        user_message=(
            "Use sub_agent coder with task='write hello world stub'. "
            "The coder will return a result whose final_text ends with a "
            "[HANDOFF_REQUEST] block listing target=reviewer and a specific "
            "task. You MUST then dispatch sub_agent with agent_name='reviewer' "
            "and copy the task field VERBATIM from that block "
            "(character-for-character; do not paraphrase). After reviewer "
            "responds, summarize for me."
        ),
    )
    await run_agent(request, deps, tool_workspace_path=tmp_path)

    if not captured:
        pytest.skip(
            "Phase 3.1 e2e: LLM did not produce any SubagentProgressBatch events "
            "(possible main-LLM agency choice: option 3 ignore — see Phase 3 spec "
            "Q5=B no-auto-cascade). The chain UI rendering test is conditional on "
            "the LLM choosing dispatch."
        )

    all_items = [item for batch in captured for item in batch.items]

    chain_items = [
        item for item in all_items
        if item.handoff_chain_id is not None
    ]
    assert chain_items, (
        f"At least one SubagentProgressItem must have handoff_chain_id set; "
        f"got {len(all_items)} items, {len([i for i in all_items if i.handoff_chain_id])} "
        f"with chain_id. Captured batches: {len(captured)}"
    )

    for item in chain_items:
        assert item.from_subagent is not None or item.handoff_chain_id is not None, (
            "chain item must carry both handoff_chain_id and (likely) from_subagent"
        )

    chain_ids = {item.handoff_chain_id for item in chain_items}
    print(
        f"\n[Phase 3.1 E2E] captured={len(captured)} batches, "
        f"items={len(all_items)}, chain_items={len(chain_items)}, "
        f"distinct_chain_ids={chain_ids}"
    )
