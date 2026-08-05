"""Per-call tool approval evaluation, shared by main runner and SubAgentExecutor.

Per ``openspec/changes/fix-subagent-approval-hook/specs/tool-approval-tiers/spec.md``
ADDED Requirement "Approval gate logic SHALL be a single shared helper used
by both runner and SubAgentExecutor".

Why this exists: V1 of the sub-agent system (Sprint 5, 2026-05-19) had this
logic inlined in ``runner.py:686-849`` and the executor reimplemented none
of it, causing tool calls inside sub-agent loops to bypass the approval gate
entirely. Extracting to a single helper makes the same logic apply to both
loops with no drift.

This module is **pure** w.r.t. side effects: it emits audit log lines and
calls the user-supplied hook, but it does not mutate the tool registry,
session store, or any other global state. Given the same inputs it produces
the same outputs (modulo timestamps in the audit lines).
"""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass, field
from typing import Any, Literal

from unione.core.agent.tools.registry import ToolContext, ToolRegistry
from unione.core.hooks import PermissionTier, ToolApprovalHook

logger = logging.getLogger(__name__)


_RANK = {"read-only": 2, "approval": 1, "yolo": 0}

_SINGLE_WORD_READS: frozenset[str] = frozenset({
    "cat", "ls", "head", "tail", "wc", "file", "stat",
    "which", "pwd", "echo", "env", "whoami", "date",
    "uname", "id", "hostname", "df", "du", "free",
    "tree", "find", "grep", "rg", "ag", "fd",
    "type", "readlink", "realpath", "basename", "dirname",
    "sort", "uniq", "cut", "tr", "awk", "sed",
    "diff", "md5sum", "sha256sum", "xxd", "hexdump",
    "jq", "yq", "curl", "wget",
    "man", "help", "command",
})

_PREFIX_READS: tuple[str, ...] = (
    "git status", "git log", "git diff", "git show",
    "git branch", "git tag", "git remote", "git rev-parse",
    "git config --get", "git config --list",
    "python -c", "python3 -c", "node -e",
    "ruby -e", "perl -e",
    "docker ps", "docker images", "docker inspect",
    "kubectl get", "kubectl describe",
    "npm list", "npm ls", "pip list", "pip show",
)


def _is_read_command(command: str) -> bool:
    stripped = command.strip()
    if not stripped:
        return False
    first_word = stripped.split()[0]
    if first_word in _SINGLE_WORD_READS:
        return True
    for prefix in _PREFIX_READS:
        if stripped.startswith(prefix):
            return True
    return False


def _is_bash_smart_override(ev: "_PerCallEval", bash_approval_mode: str) -> bool:
    if bash_approval_mode != "smart":
        return False
    if ev.canonical_name != "bash":
        return False
    cmd = ev.raw_args.get("command", "")
    return _is_read_command(cmd)


@dataclass
class _PerCallEval:
    call: dict[str, Any]
    llm_tool_name: str
    raw_args: dict[str, Any]
    canonical_name: str
    call_tier: PermissionTier
    tier_source: str
    forced_server: str | None


@dataclass
class GateOutcome:
    """Result of the pre-hook tier evaluation phase.

    Returned by ``evaluate_calls`` so callers can inspect what would be
    auto-approved, auto-denied, or sent through the hook — and decide
    whether to yield UI events (runner only) before the hook call.
    """

    auto_approved: list[dict[str, Any]] = field(default_factory=list)
    auto_denied: dict[str, str] = field(default_factory=dict)
    needs_hook: list[_PerCallEval] = field(default_factory=list)


def _emit_audit(
    audit_logger: Any,
    *,
    session_id: str,
    channel: str,
    canonical_name: str,
    tool_call_id: str,
    tier: PermissionTier,
    decision: str,
    decided_by: str,
    tier_source: str | None = None,
    forced_server: str | None = None,
    user_id: str | None = None,
    role: str | None = None,
    sandbox_backend: str | None = None,
    subagent_extras: dict[str, Any] | None = None,
) -> None:
    if audit_logger is None:
        return
    try:
        kwargs: dict[str, Any] = dict(
            conv_id=session_id,
            session_id=session_id,
            channel=channel,
            tool_name=canonical_name,
            tool_call_id=tool_call_id,
            tier=tier,
            decision=decision,
            decided_by=decided_by,
        )
        if tier_source is not None:
            kwargs["tier_source"] = tier_source
        if forced_server is not None:
            kwargs["forced_server"] = forced_server
        if user_id is not None:
            kwargs["user_id"] = user_id
        if role is not None:
            kwargs["role"] = role
        if sandbox_backend is not None:
            kwargs["sandbox_backend"] = sandbox_backend
        if subagent_extras:
            for k in (
                "subagent_name",
                "subagent_source",
                "parent_session_id",
                "subagent_depth",
            ):
                v = subagent_extras.get(k)
                if v is not None:
                    kwargs[k] = v
        try:
            audit_logger.log_decision(**kwargs)
        except TypeError:
            for new_field in (
                "tier_source",
                "forced_server",
                "user_id",
                "role",
                "sandbox_backend",
                "subagent_name",
                "subagent_source",
                "parent_session_id",
                "subagent_depth",
            ):
                kwargs.pop(new_field, None)
            audit_logger.log_decision(**kwargs)
    except Exception:
        logger.warning("audit log emit failed", exc_info=True)


def evaluate_calls(
    *,
    parsed_calls: list[tuple[dict[str, Any], str, dict[str, Any]]],
    tools: ToolRegistry,
    tool_ctx: ToolContext,
    per_turn_tier: PermissionTier,
    per_turn_source: str,
    tool_approval_hook: ToolApprovalHook | None,
    audit_logger: Any,
    channel: str,
    session_id: str,
    user_id: str | None = None,
    role: Literal["admin", "member"] | None = None,
    sandbox_backend: str | None = None,
    subagent_extras: dict[str, Any] | None = None,
    bash_approval_mode: str = "smart",
) -> GateOutcome:
    """Phase 1: per-call effective tier resolution + auto-approve / auto-deny.

    For approval-tier calls that need the hook, accumulates them in
    ``GateOutcome.needs_hook`` for the caller to invoke ``hook.before_tool_execution``
    after yielding any UI events.

    Audit emissions for auto-approve and auto-deny happen here; emissions for
    hook-decided calls happen in :func:`apply_hook_decisions`.
    """
    outcome = GateOutcome()
    eval_list: list[_PerCallEval] = []

    for call, llm_tool_name, raw_args in parsed_calls:
        tool_obj = tools.get(llm_tool_name) if llm_tool_name else None
        canonical_name = (
            getattr(tool_obj, "name", llm_tool_name)
            if tool_obj is not None
            else llm_tool_name
        )
        forced = None
        cfg = getattr(tool_obj, "server_config", None) if tool_obj is not None else None
        if cfg is not None:
            forced = getattr(cfg, "forced_tier", None)
        if forced is not None and _RANK[forced] > _RANK[per_turn_tier]:
            call_tier: PermissionTier = forced
            tier_source = "forced-by-server-config"
            forced_server = getattr(tool_obj, "server_name", None)
        else:
            call_tier = per_turn_tier
            tier_source = per_turn_source
            forced_server = None
        eval_list.append(
            _PerCallEval(
                call=call,
                llm_tool_name=llm_tool_name,
                raw_args=raw_args,
                canonical_name=canonical_name,
                call_tier=call_tier,
                tier_source=tier_source,
                forced_server=forced_server,
            )
        )

    for ev in eval_list:
        cid = ev.call.get("id", "")
        if ev.call_tier == "yolo":
            _emit_audit(
                audit_logger,
                session_id=session_id,
                channel=channel,
                canonical_name=ev.canonical_name,
                tool_call_id=cid,
                tier=ev.call_tier,
                decision="approve",
                decided_by="auto:yolo",
                tier_source=ev.tier_source,
                forced_server=ev.forced_server,
                user_id=user_id,
                role=role,
                sandbox_backend=sandbox_backend,
                subagent_extras=subagent_extras,
            )
            outcome.auto_approved.append(ev.call)
        elif ev.call_tier == "read-only":
            tool_obj = (
                tools.get(ev.llm_tool_name) if ev.llm_tool_name else None
            )
            cls = getattr(tool_obj, "tool_class", "write")
            if cls == "write":
                outcome.auto_denied[cid] = (
                    f"Tool '{ev.canonical_name}' is not available in read-only mode. "
                    "(Mode can be changed in the input footer.)"
                )
                _emit_audit(
                    audit_logger,
                    session_id=session_id,
                    channel=channel,
                    canonical_name=ev.canonical_name,
                    tool_call_id=cid,
                    tier=ev.call_tier,
                    decision="deny",
                    decided_by="auto:read-only",
                    tier_source=ev.tier_source,
                    forced_server=ev.forced_server,
                    user_id=user_id,
                    role=role,
                    sandbox_backend=sandbox_backend,
                    subagent_extras=subagent_extras,
                )
            else:
                _emit_audit(
                    audit_logger,
                    session_id=session_id,
                    channel=channel,
                    canonical_name=ev.canonical_name,
                    tool_call_id=cid,
                    tier=ev.call_tier,
                    decision="approve",
                    decided_by="auto:read-only",
                    tier_source=ev.tier_source,
                    forced_server=ev.forced_server,
                    user_id=user_id,
                    role=role,
                    sandbox_backend=sandbox_backend,
                    subagent_extras=subagent_extras,
                )
                outcome.auto_approved.append(ev.call)
        else:
            is_forced = ev.tier_source == "forced-by-server-config"
            if is_forced:
                outcome.needs_hook.append(ev)
            elif tool_approval_hook is not None:
                try:
                    sig = inspect.signature(tool_approval_hook.should_gate)
                    n_params = len([
                        p for p in sig.parameters.values()
                        if p.kind in (
                            inspect.Parameter.POSITIONAL_ONLY,
                            inspect.Parameter.POSITIONAL_OR_KEYWORD,
                        )
                    ])
                    if n_params >= 2:
                        gate = tool_approval_hook.should_gate(
                            ev.canonical_name, tool_ctx
                        )
                    else:
                        gate = tool_approval_hook.should_gate(ev.canonical_name)
                except Exception:
                    logger.exception(
                        "should_gate raised for %s; treating as gated (fail-closed)",
                        ev.canonical_name,
                    )
                    gate = True
                if gate and _is_bash_smart_override(ev, bash_approval_mode):
                    gate = False
                    _emit_audit(
                        audit_logger,
                        session_id=session_id,
                        channel=channel,
                        canonical_name=ev.canonical_name,
                        tool_call_id=cid,
                        tier=ev.call_tier,
                        decision="approve",
                        decided_by="auto:bash-smart-read",
                        tier_source=ev.tier_source,
                        forced_server=ev.forced_server,
                        user_id=user_id,
                        role=role,
                        sandbox_backend=sandbox_backend,
                        subagent_extras=subagent_extras,
                    )
                    outcome.auto_approved.append(ev.call)
                elif gate:
                    outcome.needs_hook.append(ev)
                else:
                    _emit_audit(
                        audit_logger,
                        session_id=session_id,
                        channel=channel,
                        canonical_name=ev.canonical_name,
                        tool_call_id=cid,
                        tier=ev.call_tier,
                        decision="approve",
                        decided_by="auto:not-gated",
                        tier_source=ev.tier_source,
                        forced_server=ev.forced_server,
                        user_id=user_id,
                        role=role,
                        sandbox_backend=sandbox_backend,
                        subagent_extras=subagent_extras,
                    )
                    outcome.auto_approved.append(ev.call)
            else:
                _emit_audit(
                    audit_logger,
                    session_id=session_id,
                    channel=channel,
                    canonical_name=ev.canonical_name,
                    tool_call_id=cid,
                    tier=ev.call_tier,
                    decision="approve",
                    decided_by="auto:not-gated",
                    tier_source=ev.tier_source,
                    forced_server=ev.forced_server,
                    user_id=user_id,
                    role=role,
                    sandbox_backend=sandbox_backend,
                    subagent_extras=subagent_extras,
                )
                outcome.auto_approved.append(ev.call)

    return outcome


def apply_no_hook_denials(
    *,
    outcome: GateOutcome,
    audit_logger: Any,
    channel: str,
    session_id: str,
    user_id: str | None = None,
    role: Literal["admin", "member"] | None = None,
    sandbox_backend: str | None = None,
    subagent_extras: dict[str, Any] | None = None,
) -> None:
    """Phase 2a: when no hook is configured, deny all calls in needs_hook.

    Mutates ``outcome.auto_denied`` in place and emits audit lines.
    """
    for ev in outcome.needs_hook:
        cid = ev.call.get("id", "")
        outcome.auto_denied[cid] = (
            f"Tool '{ev.canonical_name}' requires approval but no approval hook "
            "is configured for this channel."
        )
        _emit_audit(
            audit_logger,
            session_id=session_id,
            channel=channel,
            canonical_name=ev.canonical_name,
            tool_call_id=cid,
            tier="approval",
            decision="deny",
            decided_by="auto:no-hook",
            tier_source=ev.tier_source,
            forced_server=ev.forced_server,
            user_id=user_id,
            role=role,
            sandbox_backend=sandbox_backend,
            subagent_extras=subagent_extras,
        )
    outcome.needs_hook = []


async def invoke_hook_and_apply_decisions(
    *,
    outcome: GateOutcome,
    tool_approval_hook: ToolApprovalHook,
    session_id: str,
) -> None:
    """Phase 2b: hook is configured, batch-call before_tool_execution.

    Mutates ``outcome.auto_approved`` and ``outcome.auto_denied`` in place
    based on hook decisions. Caller is responsible for yielding any UI events
    (e.g. runner's ToolApprovalRequest) BEFORE invoking this function.

    Note: this does not emit audit lines for the hook decisions — the channel
    hook implementations emit their own audit via their internal AuditLogger
    handle (see WebToolApprovalHook._wait_for_user_decision).
    """
    if not outcome.needs_hook:
        return

    decisions = await tool_approval_hook.before_tool_execution(
        [
            {"id": ev.call.get("id", ""), "name": ev.canonical_name, "args": ev.raw_args}
            for ev in outcome.needs_hook
        ],
        session_id=session_id,
        tier="approval",
    )

    for idx, decision in enumerate(decisions):
        ev = outcome.needs_hook[idx]
        cid = ev.call.get("id", "")
        if decision == "deny":
            outcome.auto_denied[cid] = (
                f"Tool '{ev.canonical_name}' was denied by approval hook."
            )
        else:
            outcome.auto_approved.append(ev.call)
    outcome.needs_hook = []


def gated_calls_for_event_emission(
    outcome: GateOutcome,
) -> list[tuple[dict[str, Any], str, dict[str, Any]]]:
    """Helper for runners that need to yield UI events before the hook call.

    Returns ``(call, canonical_name, raw_args)`` tuples for each pending
    needs_hook entry.
    """
    return [(ev.call, ev.canonical_name, ev.raw_args) for ev in outcome.needs_hook]


__all__ = [
    "GateOutcome",
    "apply_no_hook_denials",
    "evaluate_calls",
    "gated_calls_for_event_emission",
    "invoke_hook_and_apply_decisions",
]
