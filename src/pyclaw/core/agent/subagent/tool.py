"""``sub_agent`` tool: the parent-agent-side gate that spawns sub-agents.

Per ``openspec/changes/add-subagent-system/specs/builtin-tools/spec.md`` ADDED
Requirement "SubAgentTool is a builtin tool with ``tool_class='write'``" and
``subagent-system/spec.md`` ADDED Requirement "SubAgentTool enforces depth
limit before invoking executor".

Why ``tool_class = "write"``:
The parent's classifier cannot reliably know what the sub-agent will do, so we
pessimistically classify the spawn itself as write-class. This means
``read-only`` tier auto-denies sub-agent invocation (per Sprint 1 read-only
auto-deny rule for write-class tools). See
``openspec/changes/add-subagent-system/specs/builtin-tools/spec.md`` rationale.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from pyclaw.core.agent.subagent.executor import SubAgentExecutor
from pyclaw.core.agent.subagent.registry import SubAgentRegistry
from pyclaw.core.agent.tools.registry import ToolContext, error_result
from pyclaw.infra.settings import SubAgentSettings
from pyclaw.models import ToolResult

logger = logging.getLogger(__name__)

_AUDIT_LOGGER_NAME = "pyclaw.audit.subagent"


_PARAMETERS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "agent_name": {
            "type": "string",
            "description": "Name of the persona to spawn (matches manifest 'name' field).",
        },
        "task": {
            "type": "string",
            "description": "Self-contained task description for the sub-agent.",
        },
        "context_hint": {
            "type": "string",
            "description": (
                "Optional hint about what context the sub-agent should know "
                "(e.g., a file path, a constraint). Sub-agent receives a "
                "fresh message history; this is the only inheritable context."
            ),
        },
    },
    "required": ["agent_name", "task"],
    "additionalProperties": False,
}


_DESCRIPTION_PERSONA_SUMMARY_CAP = 50


class SubAgentTool:
    name = "sub_agent"
    side_effect = True
    tool_class = "write"

    def __init__(
        self,
        *,
        executor: SubAgentExecutor,
        registry: SubAgentRegistry,
        settings: SubAgentSettings,
        audit_logger: logging.Logger | None = None,
    ) -> None:
        self._executor = executor
        self._registry = registry
        self._settings = settings
        self._audit = audit_logger or logging.getLogger(_AUDIT_LOGGER_NAME)
        self.parameters = _PARAMETERS_SCHEMA
        self.description = self._render_description()

    @property
    def registry(self):
        return self._registry

    @property
    def settings(self):
        return self._settings

    def refresh_description(self) -> None:
        self.description = self._render_description()

    async def execute(
        self, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        call_id = args.get("_call_id", "")

        if context.subagent_depth >= self._settings.max_depth:
            self._emit_spawn_audit(
                context=context,
                manifest_name=args.get("agent_name", "<unknown>"),
                manifest_source="<rejected>",
                outcome="depth_exceeded",
                turns=0,
                tokens_input=0,
                tokens_output=0,
                duration_seconds=0.0,
                model_used="",
                error_message=(
                    f"max sub-agent depth ({self._settings.max_depth}) exceeded"
                ),
            )
            return error_result(
                call_id,
                f"max sub-agent depth ({self._settings.max_depth}) exceeded; "
                f"sub-agents cannot spawn sub-agents in V1",
            )

        agent_name = args.get("agent_name", "")
        if not agent_name:
            return error_result(
                call_id, "sub_agent: missing required argument 'agent_name'"
            )

        task = args.get("task", "")
        if not task:
            return error_result(
                call_id, "sub_agent: missing required argument 'task'"
            )

        manifest = self._registry.get(agent_name)
        if manifest is None:
            available = ", ".join(m.name for m in self._registry.list_all())
            return error_result(
                call_id,
                f"subagent {agent_name!r} not found, available: "
                f"{available or '(none)'}",
            )

        context.extras.setdefault("subagent_registry", self._registry)
        result = await self._executor.run(manifest, task, context, call_id=call_id)

        self._emit_spawn_audit(
            context=context,
            manifest_name=manifest.name,
            manifest_source=manifest.source,
            outcome=result.outcome,
            turns=result.turns,
            tokens_input=result.tokens_input,
            tokens_output=result.tokens_output,
            duration_seconds=result.duration_seconds,
            model_used=result.model_used,
        )

        return result.tool_result

    def _render_description(self) -> str:
        manifests = self._registry.list_all()
        if not manifests:
            return (
                "Spawn a specialized sub-agent persona to delegate a self-contained "
                "task. (No personas currently installed; this tool will be hidden "
                "from the model when no manifests are present.)"
            )
        lines = [
            "Spawn a specialized sub-agent persona to delegate a self-contained "
            "task. The sub-agent runs in an isolated context with the same "
            "permission tier and sandbox as you. Available personas:",
        ]
        for manifest in manifests:
            summary = manifest.description.splitlines()[0]
            if len(summary) > _DESCRIPTION_PERSONA_SUMMARY_CAP:
                summary = summary[: _DESCRIPTION_PERSONA_SUMMARY_CAP - 1] + "…"
            lines.append(f"- {manifest.name}: {summary}")
        return "\n".join(lines)

    def _emit_spawn_audit(
        self,
        *,
        context: ToolContext,
        manifest_name: str,
        manifest_source: str,
        outcome: str,
        turns: int,
        tokens_input: int,
        tokens_output: int,
        duration_seconds: float,
        model_used: str,
        error_message: str | None = None,
    ) -> None:
        try:
            payload: dict[str, Any] = {
                "event": "subagent_invocation",
                "event_type": "subagent_spawn",
                "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "subagent_name": manifest_name,
                "subagent_source": manifest_source,
                "parent_session_id": context.session_id,
                "subagent_depth": context.subagent_depth + 1,
                "outcome": outcome,
                "turns": turns,
                "tokens_input": tokens_input,
                "tokens_output": tokens_output,
                "duration_seconds": round(duration_seconds, 3),
                "model_used": model_used,
            }
            tier = context.extras.get("permission_tier") if context.extras else None
            if tier is not None:
                payload["tier_inherited"] = tier
            batch_id = (
                context.extras.get("progress_batch_id") if context.extras else None
            )
            if batch_id is not None:
                payload["progress_batch_id"] = batch_id
            if context.extras:
                handoff_chain_id = context.extras.get("handoff_chain_id")
                if handoff_chain_id is not None:
                    payload["handoff_chain_id"] = handoff_chain_id
                handoff_hop_index = context.extras.get("handoff_hop_index")
                if handoff_hop_index is not None:
                    payload["handoff_hop_index"] = handoff_hop_index
                effective_hop_index = context.extras.get("effective_hop_index")
                if effective_hop_index is not None:
                    payload["effective_hop_index"] = effective_hop_index
                merged_from_chains = context.extras.get("merged_from_chains")
                if merged_from_chains is not None:
                    payload["merged_from_chains"] = merged_from_chains
            if context.user_id is not None:
                payload["user_id"] = context.user_id
            if context.role is not None:
                payload["role"] = context.role
            if error_message is not None:
                payload["error_message"] = error_message

            self._audit.info(
                json.dumps(payload, separators=(",", ":"), sort_keys=False)
            )
        except Exception:
            logger.warning("subagent.audit.emit_failed", exc_info=True)


__all__ = ["SubAgentTool"]
