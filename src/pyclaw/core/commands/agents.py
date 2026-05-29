"""``/agents`` slash command: list / info / reload sub-agent personas.

Per ``openspec/changes/add-subagent-system/specs/subagent-system/spec.md``
ADDED Requirement "/agents slash command provides ops visibility".

The command reaches into ``deps.tools.get("sub_agent")`` to find the
registered ``SubAgentTool`` (and from it the registry + settings + executor).
This avoids threading a separate registry handle through every channel.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from pyclaw.core.commands._helpers import check_idle
from pyclaw.core.commands.context import CommandContext

logger = logging.getLogger(__name__)


_USAGE = "用法: /agents list | info <name> | reload"


async def cmd_agents(args: str, ctx: CommandContext) -> None:
    parts = args.strip().split()
    if not parts:
        await ctx.reply(_USAGE)
        return

    sub = parts[0]
    rest = parts[1:]

    tool = ctx.deps.tools.get("sub_agent")
    if tool is None:
        subagent_settings = getattr(ctx.settings, "subagent", None)
        if subagent_settings is not None and not subagent_settings.enabled:
            await ctx.reply(
                "Sub-agent system disabled (settings.subagent.enabled=false)."
            )
        else:
            await ctx.reply(
                "Sub-agent registry is empty. Drop a manifest at one of the "
                "five discovery directories (see docs/en/subagents.md) and "
                "restart, or use `/agents reload`."
            )
        return

    registry = getattr(tool, "_registry", None)
    if registry is None:
        await ctx.reply("❌ sub_agent tool is registered but has no registry handle")
        return

    if sub == "list":
        await _cmd_agents_list(registry, ctx)
    elif sub == "info":
        await _cmd_agents_info(registry, rest, ctx)
    elif sub == "reload":
        await _cmd_agents_reload(tool, registry, ctx)
    else:
        await ctx.reply(f"❌ 未知子命令: {sub}; 支持 list / info / reload")


async def _cmd_agents_list(registry: Any, ctx: CommandContext) -> None:
    grouped = registry.list_by_source()
    if not grouped:
        await ctx.reply("📭 暂无 sub-agent 注册")
        return

    settings = ctx.settings
    subagent_settings = getattr(settings, "subagent", None)
    model_routing = (
        getattr(subagent_settings, "model_routing", {}) if subagent_settings else {}
    )
    default_model = getattr(getattr(settings, "agent", None), "default_model", "")

    lines = [f"🤖 **Sub-Agents** ({sum(len(v) for v in grouped.values())} total)"]
    for source in sorted(grouped.keys()):
        manifests = grouped[source]
        lines.append("")
        lines.append(f"**[{source}]:**")
        for manifest in manifests:
            effective_model = (
                manifest.model
                or model_routing.get(manifest.name)
                or default_model
                or "(unresolved)"
            )
            summary = manifest.description.splitlines()[0]
            if len(summary) > 80:
                summary = summary[:79] + "…"
            lines.append(
                f"  • `{manifest.name}` — {summary} (model: {effective_model})"
            )

    await ctx.reply("\n".join(lines))


async def _cmd_agents_info(
    registry: Any, rest: list[str], ctx: CommandContext
) -> None:
    if not rest:
        await ctx.reply("用法: /agents info <name>")
        return

    name = rest[0]
    manifest = registry.get(name)
    if manifest is None:
        available = ", ".join(m.name for m in registry.list_all()) or "(none)"
        await ctx.reply(f"❌ sub-agent {name!r} 未注册; 可用: {available}")
        return

    settings = ctx.settings
    subagent_settings = getattr(settings, "subagent", None)
    model_routing = (
        getattr(subagent_settings, "model_routing", {}) if subagent_settings else {}
    )
    default_model = getattr(getattr(settings, "agent", None), "default_model", "")

    if manifest.model:
        effective_model = manifest.model
        model_source = "manifest.model"
    elif model_routing.get(manifest.name):
        effective_model = model_routing[manifest.name]
        model_source = "settings.model_routing"
    else:
        effective_model = default_model or "(unresolved)"
        model_source = "agent.default_model"

    default_max_turns = (
        getattr(subagent_settings, "default_max_turns", 30)
        if subagent_settings
        else 30
    )
    default_timeout = (
        getattr(subagent_settings, "default_timeout_seconds", 300.0)
        if subagent_settings
        else 300.0
    )

    lines = [
        f"🤖 **Sub-Agent: `{manifest.name}`**",
        f"Source: `{manifest.source}`",
        f"Effective model: `{effective_model}` (from {model_source})",
        f"Max turns: {manifest.max_turns or default_max_turns}",
        f"Timeout: {manifest.timeout_seconds or default_timeout:.0f}s",
        f"Allowed tools: {manifest.allowed_tools or '(all parent tools)'}",
        "",
        "**Description:**",
        manifest.description,
    ]
    await ctx.reply("\n".join(lines))


async def _cmd_agents_reload(
    tool: Any, registry: Any, ctx: CommandContext
) -> None:
    queue = ctx.queue_registry if ctx.channel == "feishu" else ctx.session_queue
    if queue is not None:
        if await check_idle(queue, ctx.session_id, ctx.reply):
            return

    settings = ctx.settings
    subagent_settings = getattr(settings, "subagent", None)
    if subagent_settings is None or not subagent_settings.enabled:
        await ctx.reply("❌ sub-agent system disabled; cannot reload")
        return

    workspace_path = Path(ctx.workspace_base) / ctx.workspace_id

    from pyclaw.core.agent.subagent.registry import SubAgentRegistry
    from pyclaw.core.agent.system_prompt import (
        PromptInputs,
        advisory_variant_label,
    )

    def _variant(reg: Any) -> str:
        manifests = reg.list_all() if reg is not None else []
        any_can_handoff = any(getattr(m, "can_handoff_to", None) for m in manifests)
        return advisory_variant_label(
            PromptInputs(
                session_id="",
                workspace_id="",
                agent_id="",
                model="",
                subagent_registry_size=1 if manifests else 0,
                handoff_enabled=getattr(subagent_settings, "handoff_enabled", False),
                any_manifest_has_can_handoff_to=any_can_handoff,
                max_handoff_chain_length=getattr(
                    subagent_settings, "max_handoff_chain_length", 5
                ),
            )
        )

    old_variant = _variant(getattr(tool, "_registry", None))

    try:
        new_registry = SubAgentRegistry(
            subagent_settings, workspace_path=workspace_path
        )
    except Exception as exc:
        logger.warning("subagent.reload_failed", exc_info=True)
        await ctx.reply(f"❌ reload 失败: {exc}")
        return

    tool._registry = new_registry
    if hasattr(tool, "refresh_description"):
        tool.refresh_description()

    new_variant = _variant(new_registry)
    if new_variant != old_variant:
        logger.warning(
            "frozen_prefix_invalidated: subagent_advisory variant changed "
            "from %s to %s after /agents reload; downstream prompt cache may "
            "miss for next turn",
            old_variant,
            new_variant,
        )

    count = len(new_registry.list_all())
    await ctx.reply(f"✓ Sub-agent 注册重载完成（{count} 个 manifest）")
