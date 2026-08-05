from __future__ import annotations

from pathlib import Path
from typing import Any

from unione.core.agent.llm import LLMClient, LLMError, resolve_provider_for_model
from unione.core.agent.runner import AgentRunnerDeps
from unione.core.agent.tools.builtin import (
    register_builtin_tools,
    register_tier2_builtin_tools,
)
from unione.core.agent.tools.registry import ToolRegistry
from unione.core.agent.tools.workspace import WorkspaceResolver
from unione.core.context_engine import DefaultContextEngine
from unione.core.hooks import HookRegistry, ToolApprovalHook
from unione.infra.settings import Settings
from unione.infra.task_manager import TaskManager
from unione.models import AgentRunConfig, WorkspaceConfig
from unione.storage.memory.base import MemoryStore
from unione.storage.protocols import SessionStore
from unione.storage.workspace.base import WorkspaceStore


async def create_agent_runner_deps(
    settings: Settings,
    session_store: SessionStore,
    workspace_store: WorkspaceStore | None = None,
    task_manager: TaskManager | None = None,
    memory_store: MemoryStore | None = None,
    redis_client=None,
    lock_manager=None,
    tool_approval_hook: ToolApprovalHook | None = None,
    mcp_death_handler=None,
    external_tool_registrar=None,
    mcp_manager=None,
) -> AgentRunnerDeps:
    llm = LLMClient(
        default_model=settings.agent.default_model,
        providers=settings.agent.providers,
        default_provider=settings.agent.default_provider,
        unknown_prefix_policy=settings.agent.unknown_prefix_policy,
    )

    if settings.agent.providers:
        try:
            resolve_provider_for_model(
                settings.agent.default_model,
                settings.agent.providers,
                default_provider=settings.agent.default_provider,
                unknown_prefix_policy=settings.agent.unknown_prefix_policy,
            )
        except LLMError as exc:
            raise RuntimeError(
                f"agent.default_model='{settings.agent.default_model}' cannot be routed "
                f"to any configured provider. Fix configs/unione.json before starting. {exc}"
            ) from exc

    workspace_default = getattr(getattr(settings, "workspaces", None), "default", None) or str(
        Path.home() / "unione-workspace"
    )
    workspace_config = WorkspaceConfig(workspaces={"default": workspace_default})
    resolver = WorkspaceResolver(workspace_config)

    tools = ToolRegistry()
    register_builtin_tools(tools, resolver)
    register_tier2_builtin_tools(
        tools,
        resolver,
        settings.builtin_tools,
        settings.web_fetch,
        mcp_manager=mcp_manager,
        office_read_settings=settings.office_read,
    )

    config = AgentRunConfig.model_validate(
        {
            "max_iterations": settings.agent.max_iterations,
            "context_window": settings.agent.max_context_tokens,
            "timeouts": settings.agent.timeouts.model_dump(),
            "retry": settings.agent.retry.model_dump(),
            "compaction": settings.agent.compaction.model_dump(by_alias=True),
            "tools": settings.agent.tools.model_dump(),
            "prompt_budget": settings.agent.prompt_budget.model_dump(),
        }
    )

    config.prompt_budget.validate_against_context_window(config.context_window)

    bootstrap_files = list(
        getattr(getattr(settings, "workspaces", None), "bootstrap_files", None) or ["AGENTS.md"]
    )
    engine = DefaultContextEngine(
        workspace_store=workspace_store,
        bootstrap_files=bootstrap_files,
        memory_store=memory_store,
        memory_settings=settings.memory,
    )

    from unione.skills.provider import DefaultSkillProvider

    skill_provider = DefaultSkillProvider(settings=settings.skills)

    if settings.skills.progressive_disclosure:
        from unione.core.agent.tools.skill_view import SkillViewTool

        tools.register(SkillViewTool(skill_provider))

    hooks = HookRegistry()

    if memory_store is not None:
        from unione.core.agent.tools.forget import ForgetTool
        from unione.core.agent.tools.memorize import MemorizeTool

        tools.register(MemorizeTool(memory_store, session_store))
        tools.register(ForgetTool(memory_store, session_store))

        if redis_client is None:
            from unione.storage.inmemory_redis import InMemoryRedis

            redis_client = InMemoryRedis()

        from unione.core.agent.hooks.working_memory_hook import WorkingMemoryHook
        from unione.core.agent.tools.update_working_memory import (
            UpdateWorkingMemoryTool,
        )

        tools.register(UpdateWorkingMemoryTool(redis_client))
        hooks.register(WorkingMemoryHook(redis_client))

        from unione.core.agent.hooks.memory_nudge_hook import MemoryNudgeHook

        nudge_hook = MemoryNudgeHook(interval=10)
        hooks.register(nudge_hook)

        if settings.evolution.enabled:
            from unione.core.agent.hooks.sop_tracker_hook import SopCandidateTracker

            hooks.register(
                SopCandidateTracker(
                    redis_client,
                    settings.evolution,
                    task_manager=task_manager,
                    memory_store=memory_store,
                    session_store=session_store,
                    llm_client=llm,
                    nudge_hook=nudge_hook,
                )
            )

    from unione.core.agent.hooks.steer_hook import SteerHook

    hooks.register(SteerHook())

    if external_tool_registrar is not None:
        external_tool_registrar(tools)

    handoff_supervisor: Any = None
    if settings.subagent.enabled:
        from unione.core.agent.handoff_store import PendingHandoffStore
        from unione.core.agent.handoff_supervisor import HandoffSupervisor
        from unione.core.agent.subagent import (
            SubAgentExecutor,
            SubAgentRegistry,
            SubAgentTool,
        )
        from unione.core.agent.tools.reduce_subagent_results import (
            ReduceSubAgentResultsTool,
        )
        from unione.core.agent.tools.request_handoff import RequestHandoffTool

        subagent_workspace_path = resolver.resolve("default")
        subagent_registry = SubAgentRegistry(
            settings.subagent, workspace_path=subagent_workspace_path
        )
        if subagent_registry.list_all():
            subagent_executor = SubAgentExecutor(
                tool_registry=tools,
                settings=settings.subagent,
                llm_client=llm,
                memory_store=memory_store,
                default_model=settings.agent.default_model,
                tool_approval_hook=tool_approval_hook,
                decision_audit_logger=None,
            )
            tools.register(
                SubAgentTool(
                    executor=subagent_executor,
                    registry=subagent_registry,
                    settings=settings.subagent,
                )
            )
            tools.register(ReduceSubAgentResultsTool())
            tools.register(RequestHandoffTool())
            if settings.subagent.handoff_enabled:
                handoff_store = PendingHandoffStore(
                    redis_client=None,
                    ttl_seconds=(
                        settings.subagent.pending_handoff_ttl_turns * 600
                    ),
                    reverse_lookup_enabled=(
                        settings.subagent.handoff_reverse_lookup_enabled
                    ),
                )
                handoff_supervisor = HandoffSupervisor(
                    store=handoff_store,
                    max_handoff_chain_length=settings.subagent.max_handoff_chain_length,
                )

    return AgentRunnerDeps(
        llm=llm,
        tools=tools,
        context_engine=engine,
        hooks=hooks,
        session_store=session_store,
        config=config,
        workspace_store=workspace_store,
        skill_provider=skill_provider,
        task_manager=task_manager,
        lock_manager=lock_manager,
        tool_approval_hook=tool_approval_hook,
        mcp_death_handler=mcp_death_handler,
        handoff_supervisor=handoff_supervisor,
    )
