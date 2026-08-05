from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any

from unione.core.agent.tools.registry import ToolContext
from unione.models import TextBlock, ToolResult

_TARGET_PATTERN = re.compile(r"^[a-z][a-z0-9-]*$")
_TASK_MIN_CHARS = 8
_TASK_MAX_CHARS = 8192
_CONTEXT_HINT_MAX_CHARS = 16384
_TASK_MIN_DISTINCT_CHARS = 4

_PARAMETERS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "target": {
            "type": "string",
            "pattern": "^[a-z][a-z0-9-]*$",
            "description": (
                "Name of the next sub-agent to receive this task. Lowercase + "
                "hyphens, starting with a letter. Validated at runtime against "
                "the registry and your manifest's can_handoff_to whitelist (if set)."
            ),
        },
        "task": {
            "type": "string",
            "minLength": _TASK_MIN_CHARS,
            "maxLength": _TASK_MAX_CHARS,
            "description": (
                "Task description for the next sub-agent (8-8192 codepoints). "
                "Be specific; the next agent receives this as its initial user message."
            ),
        },
        "context_hint": {
            "type": "string",
            "maxLength": _CONTEXT_HINT_MAX_CHARS,
            "description": (
                "Optional context (≤16384 codepoints) to help the next agent "
                "(e.g., file paths to focus on, prior decisions). Passed alongside the task."
            ),
        },
    },
    "required": ["target", "task"],
    "additionalProperties": False,
}

_DESCRIPTION = (
    "Declare structured handoff intent: when this sub-agent has finished its "
    "primary task and the next step belongs to another sub-agent, call "
    "request_handoff(target=<name>, task=<description>, context_hint=<optional>). "
    "On success the sub-agent loop terminates and the supervisor decides whether "
    "to dispatch the suggested target. Sub-agent-only; calls are deduped (first "
    "attempt wins, success or failure)."
)


class RequestHandoffTool:
    name = "request_handoff"
    side_effect = False
    tool_class = "read"

    def __init__(self) -> None:
        self.parameters = _PARAMETERS_SCHEMA
        self.description = _DESCRIPTION

    async def execute(
        self, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        call_id = args.get("_call_id", "")
        target = args.get("target", "")
        task = args.get("task", "")
        context_hint = args.get("context_hint")

        format_error = _validate_format(target, task, context_hint)
        if format_error is not None:
            return _err(call_id, format_error)

        if context.extras.get("handoff_request_seen"):
            return _err(
                call_id,
                "request_handoff already attempted in this loop; "
                "first attempt wins (success or failure)",
            )

        context.extras["handoff_request_seen"] = True

        if context.abort.is_set() or context.extras.get("subagent_timed_out"):
            context.extras.pop("pending_handoff", None)
            return _err(
                call_id,
                "request_handoff discarded: sub-agent is aborting or timed out",
            )

        registry = context.extras.get("subagent_registry")
        manifest = context.extras.get("subagent_manifest")

        if registry is not None:
            available = registry.list_all() if hasattr(registry, "list_all") else []
            available_names = sorted(
                {m.name for m in available if hasattr(m, "name")}
            )
            if target not in available_names:
                return _err(
                    call_id,
                    f"handoff target {target!r} not found, "
                    f"available: {', '.join(available_names) or '(none)'}",
                )

        if manifest is not None and getattr(manifest, "can_handoff_to", None):
            allowed = manifest.can_handoff_to
            if target not in allowed:
                source_name = getattr(manifest, "name", "<unknown>")
                return _err(
                    call_id,
                    f"{target!r} is not in {source_name}'s handoff whitelist, "
                    f"allowed: {', '.join(allowed)}",
                )

        source_subagent = (
            getattr(manifest, "name", None) if manifest is not None else None
        )
        if source_subagent is None:
            source_subagent = context.extras.get("subagent_name", "<unknown>")

        source_chain_id = context.extras.get("handoff_chain_id") or uuid.uuid4().hex
        source_hop_index = context.extras.get("handoff_hop_index", 0)
        source_effective_hop_index = context.extras.get("effective_hop_index")
        if source_effective_hop_index is None:
            source_effective_hop_index = source_hop_index

        context.extras["pending_handoff"] = {
            "target": target,
            "task": task,
            "context_hint": context_hint,
            "source_subagent": source_subagent,
            "source_sub_session_id": context.session_id,
            "source_chain_id": source_chain_id,
            "source_hop_index": source_hop_index,
            "source_effective_hop_index": source_effective_hop_index,
        }
        context.extras["should_break_after_results"] = True

        return ToolResult(
            tool_call_id=call_id,
            content=[
                TextBlock(
                    text=f"Handoff to {target} queued; sub-agent loop ends here."
                )
            ],
            is_error=False,
        )


def _validate_format(
    target: str, task: str, context_hint: str | None
) -> str | None:
    if not target or not _TARGET_PATTERN.match(target):
        return (
            f"request_handoff target must match ^[a-z][a-z0-9-]*\\$ "
            f"(lowercase + hyphens, start with letter); received {target!r}"
        )
    task_norm = unicodedata.normalize("NFC", task)
    n = len(task_norm)
    if n < _TASK_MIN_CHARS:
        return (
            f"request_handoff task must be ≥{_TASK_MIN_CHARS} codepoints; "
            f"received {n}"
        )
    if n > _TASK_MAX_CHARS:
        return (
            f"request_handoff task must be ≤{_TASK_MAX_CHARS} codepoints; "
            f"received {n}"
        )
    if len(set(task_norm)) < _TASK_MIN_DISTINCT_CHARS:
        return (
            f"request_handoff task must contain at least "
            f"{_TASK_MIN_DISTINCT_CHARS} distinct characters; "
            f"received {len(set(task_norm))}"
        )
    if context_hint is not None:
        hint_n = len(unicodedata.normalize("NFC", context_hint))
        if hint_n > _CONTEXT_HINT_MAX_CHARS:
            return (
                f"request_handoff context_hint must be ≤{_CONTEXT_HINT_MAX_CHARS} "
                f"codepoints; received {hint_n}"
            )
    return None


def _err(call_id: str, message: str) -> ToolResult:
    return ToolResult(
        tool_call_id=call_id,
        content=[TextBlock(text=message)],
        is_error=True,
    )


__all__ = ["RequestHandoffTool"]
