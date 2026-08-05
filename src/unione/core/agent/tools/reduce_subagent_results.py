"""Phase 1 F4: ``reduce_subagent_results`` builtin tool.

Per ``openspec/changes/add-multi-agent-delegate-v15-phase1/specs/builtin-tools/spec.md``
ADDED Requirement "reduce_subagent_results tool merges N parallel sub-agent
results into one message".

The tool collapses N parallel sub-agent text results into a single message
using one of 4 strategies. It is parent-agent-only (sub-agents cannot call
it — see ``subagent-system`` spec). The ``results`` parameter is
``list[str]`` because LLMs can reliably copy ToolResult text into tool
params; preserving ``ToolResult.is_error`` across tool boundaries is not
reliable. ``first_success`` detects errors via Unione-controlled prefixes
(``[Sub-agent failed:``, ``[Sub-agent timed out at``, ``[Sub-agent aborted by parent]``).
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import UTC, datetime
from typing import Any, Literal

from unione.core.agent.tools.registry import ToolContext
from unione.models import TextBlock, ToolResult

logger = logging.getLogger(__name__)

_AUDIT_LOGGER_NAME = "unione.audit.subagent"

ReduceStrategy = Literal["concat", "merge_json", "vote", "first_success"]

_CONCAT_SEPARATOR = "\n\n---\n\n"
_ALL_FAILED_SEPARATOR = "\n---ALL FAILED---\n"
_FAILED_PREFIXES = (
    "[Sub-agent failed:",
    "[Sub-agent timed out at",
    "[Sub-agent aborted by parent]",
)


_PARAMETERS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "strategy": {
            "type": "string",
            "enum": ["concat", "merge_json", "vote", "first_success"],
        },
        "results": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Plain-text results to reduce. Pass each sub-agent ToolResult's "
                "text content as a string."
            ),
        },
    },
    "required": ["strategy", "results"],
    "additionalProperties": False,
}


_DESCRIPTION = (
    "Reduce N parallel sub-agent text results into a single message. "
    "Strategies: 'concat' joins with separator; 'merge_json' parses each as "
    "JSON and merges into list (falls back to concat on parse failure); "
    "'vote' returns the most common result (ties resolved by first occurrence); "
    "'first_success' returns the first non-error result, or aggregates all "
    "errors if every result has a Unione error prefix. Pass each sub-agent's "
    "text content as a string in the 'results' array. Parent-agent-only."
)


class ReduceSubAgentResultsTool:
    name = "reduce_subagent_results"
    side_effect = False
    tool_class = "read"

    def __init__(self, audit_logger: logging.Logger | None = None) -> None:
        self.parameters = _PARAMETERS_SCHEMA
        self.description = _DESCRIPTION
        self._audit = audit_logger or logging.getLogger(_AUDIT_LOGGER_NAME)

    async def execute(
        self, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        call_id = args.get("_call_id", "")
        strategy = args.get("strategy", "")
        results: list[str] = args.get("results", [])

        if strategy not in ("concat", "merge_json", "vote", "first_success"):
            return ToolResult(
                tool_call_id=call_id,
                content=[
                    TextBlock(
                        text=(
                            f"reduce_subagent_results: unknown strategy "
                            f"{strategy!r}; valid: concat | merge_json | vote | first_success"
                        )
                    )
                ],
                is_error=True,
            )

        n_inputs = len(results)
        text, is_error, strategy_used, fallback_reason = _apply_strategy(
            strategy, results
        )

        self._emit_audit(
            session_id=context.session_id,
            strategy_used=strategy_used,
            n_inputs=n_inputs,
            fallback_reason=fallback_reason,
        )

        return ToolResult(
            tool_call_id=call_id,
            content=[TextBlock(text=text)],
            is_error=is_error,
        )

    def _emit_audit(
        self,
        *,
        session_id: str,
        strategy_used: str,
        n_inputs: int,
        fallback_reason: str | None,
    ) -> None:
        try:
            payload: dict[str, Any] = {
                "event": "subagent_batch_reduced",
                "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "session_id": session_id,
                "strategy_used": strategy_used,
                "n_inputs": n_inputs,
            }
            if fallback_reason is not None:
                payload["fallback_reason"] = fallback_reason
            self._audit.info(
                json.dumps(payload, separators=(",", ":"), sort_keys=False)
            )
        except Exception:
            logger.warning("subagent.batch_reduced_audit.emit_failed", exc_info=True)


def _apply_strategy(
    strategy: str, results: list[str]
) -> tuple[str, bool, str, str | None]:
    if strategy == "concat":
        return _CONCAT_SEPARATOR.join(results), False, "concat", None

    if strategy == "merge_json":
        return _apply_merge_json(results)

    if strategy == "vote":
        return _apply_vote(results)

    if strategy == "first_success":
        return _apply_first_success(results)

    return "", True, strategy, "unknown_strategy"


def _apply_merge_json(
    results: list[str],
) -> tuple[str, bool, str, str | None]:
    parsed: list[Any] = []
    for entry in results:
        try:
            parsed.append(json.loads(entry))
        except (json.JSONDecodeError, ValueError) as exc:
            return (
                _CONCAT_SEPARATOR.join(results),
                False,
                "concat",
                f"merge_json_parse_failed: {exc}",
            )
    return json.dumps(parsed, separators=(",", ":")), False, "merge_json", None


def _apply_vote(results: list[str]) -> tuple[str, bool, str, str | None]:
    if not results:
        return "", False, "vote", None
    stripped_to_original: dict[str, str] = {}
    for entry in results:
        key = entry.strip()
        if key not in stripped_to_original:
            stripped_to_original[key] = entry
    counts = Counter(entry.strip() for entry in results)
    max_count = max(counts.values())
    for entry in results:
        if counts[entry.strip()] == max_count:
            return entry, False, "vote", None
    return results[0], False, "vote", None


def _apply_first_success(
    results: list[str],
) -> tuple[str, bool, str, str | None]:
    for entry in results:
        if not _is_error_text(entry):
            return entry, False, "first_success", None
    return _ALL_FAILED_SEPARATOR.join(results), True, "first_success", None


def _is_error_text(text: str) -> bool:
    return any(text.startswith(prefix) for prefix in _FAILED_PREFIXES)


__all__ = ["ReduceSubAgentResultsTool"]
