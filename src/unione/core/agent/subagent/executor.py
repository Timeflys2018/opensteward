"""Sub-agent executor.

Per ``openspec/changes/add-subagent-system/specs/subagent-system/spec.md``
ADDED Requirement "SubAgentExecutor runs sub-agents in isolated context with
shared registry, sandbox, and tier".

Key invariants enforced here (NOT in the SubAgentTool gate):

- The sub-agent's ``ToolContext`` shares ``sandbox_policy``, ``permission_tier``,
  ``workspace_path``, ``abort`` (same Event reference) with the parent. There is
  no constructor parameter, kwarg, or manifest field that allows overriding
  these — escalation is impossible by construction.
- Memory tools ``memorize`` / ``forget`` / ``update_working_memory`` are
  excluded from the effective tool list at this layer, regardless of
  ``manifest.allowed_tools``.
- ``manifest.timeout_seconds`` is hard-capped at 1800s.
- Audit log emission uses the ``unione.audit.subagent`` channel (a separate
  logger from the existing ``unione.audit.tool_approval`` to avoid grep
  collisions for Sprint 1/3 consumers).
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from unione.core.agent.subagent.manifest import AgentManifest
from unione.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    error_result,
    execute_tool_calls,
    tool_result_to_llm_content,
)
from unione.infra.settings import SubAgentSettings
from unione.models import TextBlock, ToolResult

logger = logging.getLogger(__name__)


_AUDIT_LOGGER_NAME = "unione.audit.subagent"

_TIMEOUT_HARD_CEILING_S = 1800.0

_BLOCKED_MEMORY_TOOLS: frozenset[str] = frozenset(
    {"memorize", "forget", "update_working_memory"}
)

_BLOCKED_PARENT_ONLY_TOOLS: frozenset[str] = frozenset(
    {"reduce_subagent_results"}
)


SubagentOutcome = str


@dataclass
class SubAgentRunResult:
    """Internal aggregate for executor return + audit emission.

    Returned to the ``SubAgentTool`` so it can re-emit a single
    ``subagent_spawn`` audit line with the full outcome metrics.
    """

    tool_result: ToolResult
    outcome: SubagentOutcome
    turns: int
    tokens_input: int
    tokens_output: int
    duration_seconds: float
    model_used: str


class SubAgentExecutor:
    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        settings: SubAgentSettings,
        llm_client: Any,
        memory_store: Any = None,
        audit_logger: logging.Logger | None = None,
        default_model: str | None = None,
        tool_approval_hook: Any = None,
        decision_audit_logger: Any = None,
        channel: str = "web",
    ) -> None:
        self._tools = tool_registry
        self._settings = settings
        self._llm = llm_client
        self._memory_store = memory_store
        self._default_model = default_model or getattr(
            llm_client, "default_model", None
        )
        self._audit = audit_logger or logging.getLogger(_AUDIT_LOGGER_NAME)
        self._approval_hook = tool_approval_hook
        self._decision_audit = decision_audit_logger
        self._channel = channel

    async def run(
        self,
        manifest: AgentManifest,
        task: str,
        parent_ctx: ToolContext,
        *,
        call_id: str = "",
    ) -> SubAgentRunResult:
        sub_ctx = self._build_sub_context(manifest, parent_ctx)

        if self._approval_hook is None:
            self._approval_hook = parent_ctx.extras.get("tool_approval_hook")
        if self._decision_audit is None:
            self._decision_audit = parent_ctx.extras.get("decision_audit_logger")
        if "channel" in parent_ctx.extras:
            self._channel = parent_ctx.extras.get("channel", self._channel)

        effective_model = self._resolve_model(manifest)
        max_turns = manifest.max_turns or self._settings.default_max_turns
        timeout_s = self._resolve_timeout(manifest)
        allowed_tools = self._resolve_allowed_tools(manifest)

        memory_block = await self._collect_memory_injection(parent_ctx, task, manifest)
        system_prompt = self._compose_system_prompt(manifest, memory_block)

        messages: list[dict[str, Any]] = [
            {"role": "user", "content": task},
        ]

        started_at = time.monotonic()
        try:
            outcome, turns, usage = await asyncio.wait_for(
                self._loop(
                    messages=messages,
                    system_prompt=system_prompt,
                    model=effective_model,
                    max_turns=max_turns,
                    allowed_tools=allowed_tools,
                    sub_ctx=sub_ctx,
                    parent_ctx=parent_ctx,
                    manifest=manifest,
                ),
                timeout=timeout_s,
            )
        except asyncio.TimeoutError:
            duration = time.monotonic() - started_at
            partial_text = self._extract_last_assistant_text(messages)
            prefix = (
                f"[Sub-agent timed out at {duration:.1f}s "
                f"with {self._count_assistant_turns(messages)} turns]\n"
            )
            content = prefix + (partial_text or "")
            tool_result = ToolResult(
                tool_call_id=call_id,
                content=[TextBlock(text=content)],
                is_error=False,
            )
            return SubAgentRunResult(
                tool_result=tool_result,
                outcome="timeout",
                turns=self._count_assistant_turns(messages),
                tokens_input=0,
                tokens_output=0,
                duration_seconds=duration,
                model_used=effective_model,
            )

        duration = time.monotonic() - started_at
        final_text = self._extract_last_assistant_text(messages) or ""
        pending_handoff = (
            sub_ctx.extras.get("pending_handoff")
            if outcome == "success"
            else None
        )
        metadata = (
            {"handoff_request": pending_handoff} if pending_handoff is not None else None
        )
        # Phase 3 P0: `metadata` is a sidecar that never reaches the LLM
        # (tool_result_to_llm_content reads only content[].text). The marker
        # surfaces handoff target/task into final_text so the main LLM can
        # dispatch with the verbatim task string for deterministic LCS match.
        # V1 byte-identical: appended ONLY when pending_handoff is not None.
        text_with_marker = final_text
        if pending_handoff is not None:
            text_with_marker = _append_handoff_marker(final_text, pending_handoff)
        tool_result = ToolResult(
            tool_call_id=call_id,
            content=[TextBlock(text=text_with_marker)],
            is_error=outcome != "success",
            metadata=metadata,
        )
        return SubAgentRunResult(
            tool_result=tool_result,
            outcome=outcome,
            turns=turns,
            tokens_input=usage.get("input_tokens", 0),
            tokens_output=usage.get("output_tokens", 0),
            duration_seconds=duration,
            model_used=effective_model,
        )

    def _build_sub_context(
        self, manifest: AgentManifest, parent_ctx: ToolContext
    ) -> ToolContext:
        sub_session_id = f"{parent_ctx.session_id}#sub:{uuid.uuid4().hex[:12]}"
        extras = {
            **parent_ctx.extras,
            "subagent_name": manifest.name,
            "subagent_source": manifest.source,
            "subagent_manifest": manifest,
            "parent_session_id": parent_ctx.session_id,
        }
        return ToolContext(
            workspace_id=parent_ctx.workspace_id,
            workspace_path=parent_ctx.workspace_path,
            session_id=sub_session_id,
            abort=parent_ctx.abort,
            extras=extras,
            user_id=parent_ctx.user_id,
            role=parent_ctx.role,
            user_profile=parent_ctx.user_profile,
            sandbox_policy=parent_ctx.sandbox_policy,
            subagent_depth=parent_ctx.subagent_depth + 1,
        )

    def _resolve_model(self, manifest: AgentManifest) -> str:
        if manifest.model:
            return manifest.model
        routed = self._settings.model_routing.get(manifest.name)
        if routed:
            return routed
        if self._default_model:
            return self._default_model
        raise RuntimeError(
            f"sub-agent {manifest.name!r}: no model resolved (manifest.model unset, "
            f"settings.model_routing has no entry, and llm_client has no default_model)"
        )

    def _resolve_timeout(self, manifest: AgentManifest) -> float:
        configured = manifest.timeout_seconds or self._settings.default_timeout_seconds
        return min(configured, _TIMEOUT_HARD_CEILING_S)

    def _resolve_allowed_tools(self, manifest: AgentManifest) -> set[str] | None:
        if not manifest.allowed_tools:
            return None
        return set(manifest.allowed_tools)

    async def _collect_memory_injection(
        self, parent_ctx: ToolContext, task: str, manifest: AgentManifest
    ) -> str:
        if manifest.omit_memory_context:
            return ""
        if self._memory_store is None:
            return ""
        searcher = getattr(self._memory_store, "search", None)
        if searcher is None:
            return ""
        try:
            results = await searcher(parent_ctx.session_id, task)
        except Exception:
            logger.warning(
                "subagent.memory_search_failed session=%s",
                parent_ctx.session_id,
                exc_info=True,
            )
            return ""
        if not results:
            return ""
        rendered = self._render_memory_block(results)
        return rendered

    @staticmethod
    def _render_memory_block(results: Any) -> str:
        if isinstance(results, str):
            return results
        if isinstance(results, list):
            try:
                items = "\n".join(f"- {str(r)}" for r in results)
            except Exception:
                return ""
            return f"<memory>\n{items}\n</memory>"
        return ""

    @staticmethod
    def _compose_system_prompt(manifest: AgentManifest, memory_block: str) -> str:
        if memory_block:
            return f"{manifest.system_prompt}\n\n{memory_block}".strip()
        return manifest.system_prompt.strip()

    async def _loop(
        self,
        *,
        messages: list[dict[str, Any]],
        system_prompt: str,
        model: str,
        max_turns: int,
        allowed_tools: set[str] | None,
        sub_ctx: ToolContext,
        parent_ctx: ToolContext,
        manifest: AgentManifest,
    ) -> tuple[SubagentOutcome, int, dict[str, int]]:
        usage_acc = {"input_tokens": 0, "output_tokens": 0}
        turns = 0
        outcome: SubagentOutcome = "success"

        emitter = self._resolve_progress_emitter(parent_ctx, manifest)
        loop_started_at = time.monotonic()

        try:
            for _ in range(max_turns):
                if sub_ctx.abort.is_set():
                    outcome = "aborted"
                    break

                tool_schemas = self._build_tool_schemas(allowed_tools)

                response = await self._llm.complete(
                    messages=messages,
                    model=model,
                    tools=tool_schemas,
                    system=system_prompt,
                    abort_event=sub_ctx.abort,
                )

                turns += 1
                usage = getattr(response, "usage", None)
                if usage is not None:
                    usage_acc["input_tokens"] += int(
                        getattr(usage, "input_tokens", 0) or 0
                    )
                    usage_acc["output_tokens"] += int(
                        getattr(usage, "output_tokens", 0) or 0
                    )

                assistant_text = getattr(response, "text", "") or ""
                tool_calls = list(getattr(response, "tool_calls", None) or [])

                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": assistant_text,
                }
                if tool_calls:
                    assistant_msg["tool_calls"] = tool_calls
                messages.append(assistant_msg)

                if tool_calls:
                    self._emit_progress(
                        emitter,
                        sub_ctx=sub_ctx,
                        manifest=manifest,
                        turn=turns,
                        max_turns=max_turns,
                        partial_status="tool_calling",
                        current_tool=None,
                        started_at=loop_started_at,
                    )
                else:
                    self._emit_progress(
                        emitter,
                        sub_ctx=sub_ctx,
                        manifest=manifest,
                        turn=turns,
                        max_turns=max_turns,
                        partial_status="thinking",
                        current_tool=None,
                        started_at=loop_started_at,
                    )
                    outcome = "success"
                    break

                self._emit_progress(
                    emitter,
                    sub_ctx=sub_ctx,
                    manifest=manifest,
                    turn=turns,
                    max_turns=max_turns,
                    partial_status="tool_running",
                    current_tool=self._first_tool_name(tool_calls),
                    started_at=loop_started_at,
                )

                tool_results = await self._dispatch_tool_calls(
                    tool_calls, allowed_tools, sub_ctx, parent_ctx, manifest
                )

                self._emit_progress(
                    emitter,
                    sub_ctx=sub_ctx,
                    manifest=manifest,
                    turn=turns,
                    max_turns=max_turns,
                    partial_status="tool_calling",
                    current_tool=None,
                    started_at=loop_started_at,
                )

                for call, result in zip(tool_calls, tool_results, strict=False):
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.get("id", "") or result.tool_call_id,
                            "content": tool_result_to_llm_content(result),
                        }
                    )

                if sub_ctx.extras.get("should_break_after_results"):
                    outcome = "success"
                    break
            else:
                outcome = "max_turns_exceeded"
        except asyncio.CancelledError:
            self._emit_terminal(
                emitter,
                sub_ctx=sub_ctx,
                manifest=manifest,
                turn=turns,
                max_turns=max_turns,
                partial_status="aborted",
                started_at=loop_started_at,
            )
            raise
        except Exception:
            self._emit_terminal(
                emitter,
                sub_ctx=sub_ctx,
                manifest=manifest,
                turn=turns,
                max_turns=max_turns,
                partial_status="failed",
                started_at=loop_started_at,
            )
            raise

        terminal_status = {
            "success": "completed",
            "aborted": "aborted",
            "max_turns_exceeded": "failed",
        }.get(outcome, "failed")
        self._emit_terminal(
            emitter,
            sub_ctx=sub_ctx,
            manifest=manifest,
            turn=turns,
            max_turns=max_turns,
            partial_status=terminal_status,
            started_at=loop_started_at,
        )

        return outcome, turns, usage_acc

    @staticmethod
    def _resolve_progress_emitter(
        parent_ctx: ToolContext, manifest: AgentManifest
    ) -> Any:
        if manifest.omit_streaming_progress:
            return None
        return parent_ctx.extras.get("subagent_progress_emitter")

    @staticmethod
    def _first_tool_name(tool_calls: list[dict[str, Any]]) -> str | None:
        if not tool_calls:
            return None
        fn = tool_calls[0].get("function") or {}
        raw = fn.get("name") or ""
        return raw.replace("__", ":", 1) if "__" in raw else (raw or None)

    def _emit_progress(
        self,
        emitter: Any,
        *,
        sub_ctx: ToolContext,
        manifest: AgentManifest,
        turn: int,
        max_turns: int,
        partial_status: str,
        current_tool: str | None,
        started_at: float,
    ) -> None:
        if emitter is None:
            return
        try:
            from unione.models.agent import SubagentProgressItem

            handoff_chain_id = sub_ctx.extras.get("handoff_chain_id")
            from_subagent: str | None = None
            if handoff_chain_id is not None:
                pending = sub_ctx.extras.get("pending_handoff_source_subagent")
                if pending is not None:
                    from_subagent = pending
            item = SubagentProgressItem(
                sub_session_id=sub_ctx.session_id,
                subagent_name=manifest.name,
                turn=max(1, turn),
                max_turns=max_turns,
                partial_status=partial_status,
                current_tool=current_tool,
                duration_so_far=max(0.0, time.monotonic() - started_at),
                handoff_chain_id=handoff_chain_id,
                from_subagent=from_subagent,
            )
            emitter.update(item)
        except Exception:
            logger.warning(
                "subagent.progress.emit_failed name=%s status=%s",
                manifest.name,
                partial_status,
                exc_info=True,
            )

    def _emit_terminal(
        self,
        emitter: Any,
        *,
        sub_ctx: ToolContext,
        manifest: AgentManifest,
        turn: int,
        max_turns: int,
        partial_status: str,
        started_at: float,
    ) -> None:
        self._emit_progress(
            emitter,
            sub_ctx=sub_ctx,
            manifest=manifest,
            turn=turn,
            max_turns=max_turns,
            partial_status=partial_status,
            current_tool=None,
            started_at=started_at,
        )

    def _build_tool_schemas(
        self, allowed_tools: set[str] | None
    ) -> list[dict[str, Any]]:
        all_schemas = self._tools.list_for_llm()
        filtered: list[dict[str, Any]] = []
        for schema in all_schemas:
            fn = schema.get("function") or {}
            name = fn.get("name") or ""
            canonical = name.replace("__", ":", 1) if "__" in name else name
            if canonical in _BLOCKED_MEMORY_TOOLS:
                continue
            if canonical in _BLOCKED_PARENT_ONLY_TOOLS:
                continue
            if canonical == "sub_agent":
                continue
            if allowed_tools is not None and canonical not in allowed_tools:
                continue
            filtered.append(schema)
        return filtered

    async def _dispatch_tool_calls(
        self,
        tool_calls: list[dict[str, Any]],
        allowed_tools: set[str] | None,
        sub_ctx: ToolContext,
        parent_ctx: ToolContext,
        manifest: AgentManifest,
    ) -> list[ToolResult]:
        from unione.core.agent import approval_gate

        prebuilt_results: dict[int, ToolResult] = {}
        survived: list[tuple[int, dict[str, Any]]] = []

        for idx, call in enumerate(tool_calls):
            fn = call.get("function") or {}
            requested = fn.get("name") or ""
            canonical = (
                requested.replace("__", ":", 1) if "__" in requested else requested
            )
            call_id = call.get("id", "")

            if canonical in _BLOCKED_MEMORY_TOOLS:
                prebuilt_results[idx] = error_result(
                    call_id,
                    "memory tools (memorize/forget/update_working_memory) are not "
                    "available in sub-agents; return findings to the main agent",
                )
                continue

            if canonical in _BLOCKED_PARENT_ONLY_TOOLS:
                prebuilt_results[idx] = error_result(
                    call_id,
                    "reduce_subagent_results is parent-agent-only; "
                    "sub-agents return raw results",
                )
                continue

            if canonical == "sub_agent":
                prebuilt_results[idx] = error_result(
                    call_id,
                    "sub_agent tool is not invocable from inside a sub-agent loop",
                )
                continue

            if allowed_tools is not None and canonical not in allowed_tools:
                prebuilt_results[idx] = error_result(
                    call_id,
                    f"tool {canonical!r} not in allowed_tools for this sub-agent",
                )
                continue

            survived.append((idx, call))

        parent_tier = parent_ctx.extras.get("permission_tier", "approval")
        subagent_extras = {
            "subagent_name": manifest.name,
            "subagent_source": manifest.source,
            "parent_session_id": parent_ctx.session_id,
            "subagent_depth": sub_ctx.subagent_depth,
        }

        parsed_for_helper: list[
            tuple[dict[str, Any], str, dict[str, Any]]
        ] = []
        for _idx, call in survived:
            fn = call.get("function") or {}
            requested = fn.get("name") or ""
            raw_args = fn.get("arguments") or {}
            if isinstance(raw_args, str):
                import json as _json

                try:
                    raw_args = _json.loads(raw_args)
                except Exception:
                    raw_args = {"_raw": raw_args}
            parsed_for_helper.append((call, requested, raw_args))

        gate_outcome = approval_gate.evaluate_calls(
            parsed_calls=parsed_for_helper,
            tools=self._tools,
            tool_ctx=sub_ctx,
            per_turn_tier=parent_tier,
            per_turn_source="inherited-from-parent",
            tool_approval_hook=self._approval_hook,
            audit_logger=self._decision_audit,
            channel=self._channel,
            session_id=sub_ctx.session_id,
            user_id=parent_ctx.user_id,
            role=parent_ctx.role,
            sandbox_backend=getattr(parent_ctx.sandbox_policy, "backend", None),
            subagent_extras=subagent_extras,
        )

        if gate_outcome.needs_hook and self._approval_hook is None:
            approval_gate.apply_no_hook_denials(
                outcome=gate_outcome,
                audit_logger=self._decision_audit,
                channel=self._channel,
                session_id=sub_ctx.session_id,
                user_id=parent_ctx.user_id,
                role=parent_ctx.role,
                sandbox_backend=getattr(parent_ctx.sandbox_policy, "backend", None),
                subagent_extras=subagent_extras,
            )
        elif gate_outcome.needs_hook:
            await approval_gate.invoke_hook_and_apply_decisions(
                outcome=gate_outcome,
                tool_approval_hook=self._approval_hook,
                session_id=sub_ctx.session_id,
            )

        approved_ids = {c.get("id", "") for c in gate_outcome.auto_approved}
        denied_ids = gate_outcome.auto_denied

        for idx, call in survived:
            cid = call.get("id", "")
            if cid in denied_ids:
                prebuilt_results[idx] = error_result(cid, denied_ids[cid])

        approved_calls = [
            call for _idx, call in survived if call.get("id", "") in approved_ids
        ]

        executed: list[ToolResult] = []
        if approved_calls:
            executed = await execute_tool_calls(self._tools, approved_calls, sub_ctx)

        executed_by_id: dict[str, ToolResult] = {}
        for call, result in zip(approved_calls, executed, strict=False):
            executed_by_id[call.get("id", "")] = result

        results: list[ToolResult] = []
        for idx in range(len(tool_calls)):
            if idx in prebuilt_results:
                results.append(prebuilt_results[idx])
            else:
                cid = tool_calls[idx].get("id", "")
                if cid in executed_by_id:
                    results.append(executed_by_id[cid])
                else:
                    results.append(
                        error_result(cid, "internal: missing dispatch result")
                    )
        return results

    @staticmethod
    def _extract_last_assistant_text(messages: list[dict[str, Any]]) -> str | None:
        for msg in reversed(messages):
            if msg.get("role") == "assistant":
                content = msg.get("content")
                if isinstance(content, str) and content:
                    return content
        return None

    @staticmethod
    def _count_assistant_turns(messages: list[dict[str, Any]]) -> int:
        return sum(1 for m in messages if m.get("role") == "assistant")


def _append_handoff_marker(
    final_text: str, pending_handoff: dict[str, Any]
) -> str:
    target = pending_handoff.get("target", "")
    task = pending_handoff.get("task", "")
    context_hint = pending_handoff.get("context_hint")
    lines = [
        "",
        "[HANDOFF_REQUEST]",
        f"target: {target}",
        f"task: {task}",
    ]
    if context_hint:
        lines.append(f"context_hint: {context_hint}")
    lines.append("[/HANDOFF_REQUEST]")
    suffix = "\n".join(lines)
    if final_text:
        return f"{final_text}\n{suffix}"
    return suffix.lstrip("\n")


__all__ = ["SubAgentExecutor", "SubAgentRunResult"]
