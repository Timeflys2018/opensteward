from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from pyclaw.models import TextBlock, ToolResult

logger = logging.getLogger(__name__)

ToolClass = Literal["read", "memory-write-safe", "write"]
"""Permission classification consumed by the runner under ``read-only`` tier.

- ``read``: pure read or session-isolated mutation (e.g. ``update_working_memory``)
- ``memory-write-safe``: writes to L2/L3 memory with the subsystem's own guards
  (e.g. ``memorize``); allowed in ``read-only`` per spec ``tool-approval-tiers``
- ``write``: file mutation, shell, destructive memory ops; auto-denied in
  ``read-only`` tier
"""


def _default_sandbox_policy() -> Any:
    from pyclaw.sandbox.no_sandbox import NoSandboxPolicy

    return NoSandboxPolicy()


@dataclass
class ToolContext:
    workspace_id: str
    workspace_path: Path
    session_id: str
    abort: asyncio.Event = field(default_factory=asyncio.Event)
    extras: dict[str, Any] = field(default_factory=dict)
    user_id: str | None = None
    role: Literal["admin", "member"] | None = None
    user_profile: Any = None
    sandbox_policy: Any = field(default_factory=_default_sandbox_policy)
    subagent_depth: int = 0


@runtime_checkable
class Tool(Protocol):
    name: str
    description: str
    parameters: dict[str, Any]
    side_effect: bool
    tool_class: str

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult: ...


async def check_abort_or_run(
    tool: Tool,
    args: dict[str, Any],
    context: ToolContext,
) -> ToolResult:
    call_id = args.get("_call_id", "")
    if context.abort.is_set():
        return _error(call_id, f"{tool.name}: aborted before execution")
    return await tool.execute(args, context)


def wrap_tool_with_abort(tool: Tool) -> Tool:
    wrapped_class: ToolClass = getattr(tool, "tool_class", "write")

    class _AbortWrapped:
        name = tool.name
        description = tool.description
        parameters = tool.parameters
        side_effect = tool.side_effect
        tool_class: str = wrapped_class
        timeout_seconds = getattr(tool, "timeout_seconds", None)
        max_output_chars = getattr(tool, "max_output_chars", None)

        async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
            return await check_abort_or_run(tool, args, context)

    return _AbortWrapped()  # type: ignore[return-value]


def _tool_timeout_seconds(tool: Tool, default_s: float) -> float:
    override = getattr(tool, "timeout_seconds", None)
    if override is None:
        return default_s
    try:
        value = float(override)
    except (TypeError, ValueError):
        return default_s
    return value if value > 0 else 0.0


_VALID_TOOL_CLASSES: frozenset[str] = frozenset(("read", "memory-write-safe", "write"))


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool {tool.name!r} already registered")
        cls = getattr(tool, "tool_class", None)
        if cls not in _VALID_TOOL_CLASSES:
            raise ValueError(
                f"tool {tool.name!r} missing or invalid tool_class "
                f"(got {cls!r}; expected one of {sorted(_VALID_TOOL_CLASSES)})"
            )
        is_mcp_imported = hasattr(tool, "server_config")
        if not is_mcp_imported and "__" in tool.name:
            raise ValueError(
                f"non-MCP tool {tool.name!r} must not contain '__' "
                f"(reserved for the LLM-API ':' → '__' rewrite output)"
            )
        if ":" in tool.name and not is_mcp_imported:
            raise ValueError(
                f"non-MCP tool {tool.name!r} must not contain ':' "
                f"(reserved for the canonical '{{server}}:{{tool}}' MCP namespace)"
            )
        if is_mcp_imported and tool.name.count(":") != 1:
            raise ValueError(
                f"MCP-imported tool {tool.name!r} must contain exactly one ':' "
                f"(canonical form is '{{server}}:{{tool}}')"
            )
        if is_mcp_imported:
            server_part = tool.name.split(":", 1)[0]
            if "__" in server_part:
                raise ValueError(
                    f"MCP-imported tool {tool.name!r} server prefix must not contain '__' "
                    f"(would collide with the LLM-API rewrite)"
                )
        self._tools[tool.name] = tool

    def unregister(self, name: str) -> bool:
        if name in self._tools:
            del self._tools[name]
            return True
        return False

    def get(self, name: str | None) -> Tool | None:
        if not name:
            return None
        tool = self._tools.get(name)
        if tool is not None:
            return tool
        if "__" in name:
            canonical = name.replace("__", ":", 1)
            return self._tools.get(canonical)
        return None

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def list_for_llm(self) -> list[dict[str, Any]]:
        return [self._to_openai_function(t) for t in self._tools.values()]

    @staticmethod
    def _to_openai_function(tool: Tool) -> dict[str, Any]:
        params = tool.parameters or {"type": "object", "properties": {}}
        if "type" not in params:
            params = {"type": "object", "properties": params.get("properties", params)}
        llm_name = tool.name.replace(":", "__") if ":" in tool.name else tool.name
        return {
            "type": "function",
            "function": {
                "name": llm_name,
                "description": tool.description,
                "parameters": params,
            },
        }


_SUBAGENT_TOOL_NAME = "sub_agent"
_SUBAGENT_PARALLEL_DEFAULT_LIMIT = 5

_PARENT_BLOCKED_TOOLS: dict[str, str] = {
    "request_handoff": (
        "request_handoff is sub-agent-only; parent agents dispatch sub_agent directly"
    ),
}


async def execute_tool_calls(
    registry: ToolRegistry,
    tool_calls: list[dict[str, Any]],
    context: ToolContext,
    *,
    default_tool_timeout_s: float = 120.0,
    subagent_max_parallel_per_turn: int = _SUBAGENT_PARALLEL_DEFAULT_LIMIT,
) -> list[ToolResult]:
    parallel: list[tuple[int, dict[str, Any]]] = []
    sequential: list[tuple[int, dict[str, Any]]] = []
    subagent_parallel: list[tuple[int, dict[str, Any]]] = []
    parent_blocked: list[tuple[int, dict[str, Any], str]] = []

    is_parent_agent = context.subagent_depth == 0

    for i, call in enumerate(tool_calls):
        name = _function_name(call)
        if (
            is_parent_agent
            and name is not None
            and name in _PARENT_BLOCKED_TOOLS
        ):
            parent_blocked.append((i, call, _PARENT_BLOCKED_TOOLS[name]))
            continue
        tool = registry.get(name) if name else None
        if name == _SUBAGENT_TOOL_NAME and tool is not None:
            subagent_parallel.append((i, call))
        elif tool is None or tool.side_effect:
            sequential.append((i, call))
        else:
            parallel.append((i, call))

    results: list[ToolResult | None] = [None] * len(tool_calls)

    for i, call, message in parent_blocked:
        results[i] = _error(call.get("id", ""), message)

    async def run_one(
        i: int, call: dict[str, Any], ctx_override: ToolContext | None = None
    ) -> None:
        results[i] = await _dispatch_single(
            registry,
            call,
            ctx_override or context,
            default_timeout_s=default_tool_timeout_s,
        )

    if parallel:
        await asyncio.gather(*(run_one(i, c) for i, c in parallel))
    for i, call in sequential:
        await run_one(i, call)

    if subagent_parallel:
        await _run_subagent_parallel_bucket(
            subagent_parallel,
            registry,
            context,
            results,
            max_parallel_per_turn=subagent_max_parallel_per_turn,
            default_tool_timeout_s=default_tool_timeout_s,
        )

    final: list[ToolResult] = []
    for r in results:
        assert r is not None
        final.append(r)
    return final


async def _run_subagent_parallel_bucket(
    subagent_parallel: list[tuple[int, dict[str, Any]]],
    registry: ToolRegistry,
    parent_context: ToolContext,
    results: list[ToolResult | None],
    *,
    max_parallel_per_turn: int,
    default_tool_timeout_s: float,
) -> None:
    import contextlib
    import uuid as _uuid
    from dataclasses import replace as _replace

    from pyclaw.core.agent.tools.subagent_progress_emitter import (
        SubagentProgressEmitter,
    )
    from pyclaw.models import TextBlock

    requested_n = len(subagent_parallel)
    accepted = subagent_parallel[:max_parallel_per_turn]
    rejected = subagent_parallel[max_parallel_per_turn:]
    accepted_n = len(accepted)
    rejected_n = len(rejected)

    handoff_extras_by_call_id: dict[str, dict[str, Any]] = (
        parent_context.extras.get("pending_handoff_dispatch_extras") or {}
    )
    # Phase 3.1: emitter activates for fan-out N>=2 OR accepted N>=1 chain dispatch.
    # Defensive intersect with accepted call_ids so rate-limited chain calls
    # never spuriously trigger emitter for non-chain siblings.
    has_accepted_chain_dispatch = any(
        call.get("id") in handoff_extras_by_call_id for _, call in accepted
    )

    batch_id: str | None = None
    if accepted_n >= 2 or has_accepted_chain_dispatch:
        batch_id = _uuid.uuid4().hex

    for idx, call in rejected:
        call_id = call.get("id", "")
        results[idx] = ToolResult(
            tool_call_id=call_id,
            content=[
                TextBlock(
                    text=(
                        f"[Sub-agent rate-limited] sub-agent fan-out limited to "
                        f"{max_parallel_per_turn} per turn; emit remaining "
                        f"{rejected_n} calls in subsequent turns"
                    )
                )
            ],
            is_error=True,
        )

    if rejected_n > 0:
        _emit_fanout_rate_limited_audit(
            parent_session_id=parent_context.session_id,
            requested_n=requested_n,
            accepted_n=accepted_n,
            rejected_n=rejected_n,
            progress_batch_id=batch_id,
        )

    if not accepted:
        return

    emitter: SubagentProgressEmitter | None = None
    flush_task: asyncio.Task[None] | None = None
    if (accepted_n >= 2 or has_accepted_chain_dispatch) and batch_id is not None:
        sink = parent_context.extras.get("subagent_progress_sink")
        emitter = SubagentProgressEmitter(
            progress_batch_id=batch_id,
            sink=sink,
        )
        flush_task = asyncio.create_task(emitter._flush_loop())

    def _build_per_call_ctx(call: dict[str, Any]) -> ToolContext:
        if batch_id is None and not handoff_extras_by_call_id:
            return parent_context
        per_call_extras = dict(parent_context.extras)
        if batch_id is not None:
            per_call_extras["progress_batch_id"] = batch_id
            if emitter is not None:
                per_call_extras["subagent_progress_emitter"] = emitter
        call_id = call.get("id", "")
        handoff_extras = handoff_extras_by_call_id.get(call_id)
        if handoff_extras:
            per_call_extras.update(handoff_extras)
        return _replace(parent_context, extras=per_call_extras)

    coros = [
        _execute_subagent_with_failsoft(
            registry,
            call,
            _build_per_call_ctx(call),
            default_timeout_s=default_tool_timeout_s,
        )
        for _idx, call in accepted
    ]

    try:
        gathered = await asyncio.gather(*coros)
        for (idx, _call), tool_result in zip(accepted, gathered, strict=True):
            results[idx] = tool_result
    finally:
        if emitter is not None:
            try:
                await emitter.flush_final()
            except Exception:
                logger.warning("subagent.progress.flush_final_failed", exc_info=True)
        if flush_task is not None:
            flush_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await flush_task


async def _execute_subagent_with_failsoft(
    registry: ToolRegistry,
    call: dict[str, Any],
    context: ToolContext,
    *,
    default_timeout_s: float,
) -> ToolResult:
    """Execute a single sub_agent call with Phase 1 fail-soft semantics.

    Differs from ``_dispatch_single`` in two ways:

    1. Uses the ``[Sub-agent failed: <ExcType>] <message>`` prefix for
       per-task failures (vs. the generic ``"<name> raised <ExcType>: ..."``).
    2. Treats ``asyncio.CancelledError`` as parent-abort with a distinct
       prefix ``[Sub-agent aborted by parent]``.

    The wrapping uses ``isinstance(BaseException)`` (NOT ``Exception``) so
    Python 3.12's ``CancelledError`` (a direct ``BaseException`` subclass)
    is wrapped correctly. ``KeyboardInterrupt`` and ``SystemExit`` propagate
    as documented in the spec.
    """
    from pyclaw.core.agent.runtime_util import (
        AgentAbortedError,
        AgentTimeoutError,
        run_with_timeout,
    )
    from pyclaw.models import TextBlock

    call_id = call.get("id", "")
    name = _function_name(call) or "sub_agent"
    args = _function_args(call)

    tool = registry.get(name)
    if tool is None:
        return _error(call_id, f"tool {name!r} not registered")

    tool_timeout_s = _tool_timeout_seconds(tool, default_timeout_s)

    try:
        return await run_with_timeout(
            tool.execute(args, context),
            timeout_s=tool_timeout_s,
            abort_event=context.abort,
            kind="tool",
        )
    except (AgentAbortedError, asyncio.CancelledError):
        return ToolResult(
            tool_call_id=call_id,
            content=[
                TextBlock(text=f"[Sub-agent aborted by parent] {name}")
            ],
            is_error=True,
        )
    except AgentTimeoutError as te:
        return ToolResult(
            tool_call_id=call_id,
            content=[
                TextBlock(
                    text=f"[Sub-agent failed: TimeoutError] {name} timed out after {te.limit_seconds}s"
                )
            ],
            is_error=True,
        )
    except KeyboardInterrupt:
        raise
    except SystemExit:
        raise
    except BaseException as exc:
        return ToolResult(
            tool_call_id=call_id,
            content=[
                TextBlock(text=f"[Sub-agent failed: {type(exc).__name__}] {exc}")
            ],
            is_error=True,
        )


def _emit_fanout_rate_limited_audit(
    *,
    parent_session_id: str,
    requested_n: int,
    accepted_n: int,
    rejected_n: int,
    progress_batch_id: str | None,
) -> None:
    from datetime import UTC, datetime
    import json as _json

    audit_logger = logging.getLogger("pyclaw.audit.subagent")
    payload: dict[str, Any] = {
        "event": "subagent_fanout_rate_limited",
        "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "parent_session_id": parent_session_id,
        "requested_n": requested_n,
        "accepted_n": accepted_n,
        "rejected_n": rejected_n,
    }
    if progress_batch_id is not None:
        payload["progress_batch_id"] = progress_batch_id
    try:
        audit_logger.info(_json.dumps(payload, separators=(",", ":"), sort_keys=False))
    except Exception:
        logger.warning("subagent.fanout_audit.emit_failed", exc_info=True)


async def _dispatch_single(
    registry: ToolRegistry,
    call: dict[str, Any],
    context: ToolContext,
    *,
    default_timeout_s: float = 120.0,
) -> ToolResult:
    from pyclaw.core.agent.runtime_util import (
        AgentAbortedError,
        AgentTimeoutError,
        run_with_timeout,
    )
    from pyclaw.integrations.mcp.errors import MCPServerDeadError

    call_id = call.get("id", "")
    name = _function_name(call)
    args = _function_args(call)

    if not name:
        return _error(call_id, "tool call missing function name")

    tool = registry.get(name)
    if tool is None:
        return _error(call_id, f"tool {name!r} not registered")

    tool_timeout_s = _tool_timeout_seconds(tool, default_timeout_s)

    try:
        return await run_with_timeout(
            tool.execute(args, context),
            timeout_s=tool_timeout_s,
            abort_event=context.abort,
            kind="tool",
        )
    except AgentTimeoutError as te:
        return _error(call_id, f"{name} timed out after {te.limit_seconds}s")
    except AgentAbortedError:
        return _error(call_id, f"{name} aborted")
    except MCPServerDeadError as dead:
        tm = context.extras.get("task_manager")
        handler = context.extras.get("mcp_death_handler")
        if tm is not None and handler is not None:
            try:
                tm.spawn(
                    name=f"mcp:death:{dead.server_name}",
                    coro=handler(dead.server_name),
                    category="mcp",
                )
            except Exception as spawn_exc:
                logger.warning(
                    "mcp.death_handler_skipped name=%s reason=%s",
                    dead.server_name,
                    type(spawn_exc).__name__,
                )
        return _error(
            call_id,
            f"MCP server {dead.server_name!r} is unavailable. "
            f"Removed from this conversation. Use /mcp restart {dead.server_name} to retry.",
        )
    except Exception as exc:
        return _error(call_id, f"{name} raised {type(exc).__name__}: {exc}")


def _function_name(call: dict[str, Any]) -> str | None:
    fn = call.get("function") or {}
    return fn.get("name") if isinstance(fn, dict) else None


def _function_args(call: dict[str, Any]) -> dict[str, Any]:
    fn = call.get("function") or {}
    args = fn.get("arguments") if isinstance(fn, dict) else None
    if isinstance(args, dict):
        return args
    if isinstance(args, str):
        import json

        try:
            parsed = json.loads(args)
            return parsed if isinstance(parsed, dict) else {"_raw": args}
        except json.JSONDecodeError:
            return {"_raw": args}
    return {}


def _error(tool_call_id: str, message: str) -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call_id,
        content=[TextBlock(text=message)],
        is_error=True,
    )


def text_result(tool_call_id: str, text: str) -> ToolResult:
    return ToolResult(tool_call_id=tool_call_id, content=[TextBlock(text=text)], is_error=False)


def error_result(tool_call_id: str, text: str) -> ToolResult:
    return ToolResult(tool_call_id=tool_call_id, content=[TextBlock(text=text)], is_error=True)


def tool_result_to_llm_content(result: ToolResult) -> str:
    parts: list[str] = []
    for block in result.content:
        if isinstance(block, TextBlock):
            parts.append(block.text)
    return "\n".join(parts) if parts else ""
