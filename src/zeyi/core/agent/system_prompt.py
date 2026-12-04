from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from zeyi.core.hooks import HookRegistry, PromptBuildContext
from zeyi.core.tokens import estimate_tokens, truncate_to_tokens
from zeyi.core.utils.xml import xml_escape

logger = logging.getLogger(__name__)

DEFAULT_IDENTITY = "You are Zeyi, a multi-channel AI assistant with tool access."


@dataclass(frozen=True)
class PersonaParts:
    """人格分两段：``core`` 永不裁剪，``appendix`` 是最先被裁剪的一段。"""

    core: str
    appendix: str = ""

    def __post_init__(self) -> None:
        if not self.core.strip():
            raise ValueError("persona core must not be empty or whitespace-only")


@dataclass
class SkillSummary:
    name: str
    description: str
    location: str


@dataclass
class PromptInputs:
    session_id: str
    workspace_id: str
    agent_id: str
    model: str
    tools: Sequence[tuple[str, str]] = ()
    skills: Sequence[SkillSummary] = ()
    skills_prompt: str | None = None
    workspace_path: str | None = None
    now_iso: str | None = None
    identity: str = DEFAULT_IDENTITY
    persona_appendix: str | None = None
    subagent_registry_size: int = 0
    handoff_enabled: bool = False
    any_manifest_has_can_handoff_to: bool = False
    max_handoff_chain_length: int = 5


@dataclass
class PromptSection:
    name: str
    text: str
    truncatable: bool = True
    estimated_tokens: int = field(init=False)

    def __post_init__(self) -> None:
        self.estimated_tokens = estimate_tokens(self.text)


@dataclass
class SystemPromptResult:
    text: str
    sections: list[PromptSection]
    token_breakdown: dict[str, int]

    @classmethod
    def from_sections(cls, sections: list[PromptSection]) -> SystemPromptResult:
        text = "\n\n".join(s.text for s in sections)
        token_breakdown = {s.name: s.estimated_tokens for s in sections}
        return cls(text=text, sections=list(sections), token_breakdown=token_breakdown)


def identity_section(inputs: PromptInputs) -> str:
    return inputs.identity


def tooling_section(inputs: PromptInputs) -> str | None:
    if not inputs.tools:
        return None
    lines = ["## Tools", "You have access to the following tools. Use them when helpful."]
    for name, desc in inputs.tools:
        desc_short = (desc or "").split("\n", 1)[0].strip()
        lines.append(f"- `{name}` — {desc_short}")
    return "\n".join(lines)


def skills_section(inputs: PromptInputs) -> str | None:
    if not inputs.skills:
        return None
    lines = [
        "## Available Skills",
        "Before replying, scan the skill descriptions below. "
        "If one applies, read its SKILL.md file at the location with the read tool, then follow it.",
        "",
        "<available_skills>",
    ]
    for skill in inputs.skills:
        lines.append("  <skill>")
        lines.append(f"    <name>{xml_escape(skill.name)}</name>")
        lines.append(f"    <description>{xml_escape(skill.description)}</description>")
        lines.append(f"    <location>{xml_escape(skill.location)}</location>")
        lines.append("  </skill>")
    lines.append("</available_skills>")
    return "\n".join(lines)


def workspace_section(inputs: PromptInputs) -> str | None:
    if not inputs.workspace_path:
        return None
    return (
        "## Workspace\n"
        f"Working directory: `{inputs.workspace_path}`\n"
        f"Workspace id: `{inputs.workspace_id}`"
    )


def runtime_section(inputs: PromptInputs) -> str:
    now = inputs.now_iso or datetime.now(UTC).isoformat()
    return (
        "## Runtime\n"
        f"agent={inputs.agent_id} | model={inputs.model} | session={inputs.session_id} | time={now}"
    )


_SUBAGENT_ADVISORY_TEXT = (
    "## Sub-Agent Fan-Out\n"
    "You can spawn multiple sub-agents in parallel by emitting multiple "
    "sub_agent tool calls in the same response. Use parallel fan-out when "
    "sub-tasks are independent (e.g., have 3 sub-agents research different "
    "files, evaluate alternatives in parallel). The runtime executes them "
    "concurrently and returns separate results to you.\n"
    "\n"
    "Tool execution order within a single turn: read-class tools first, "
    "write-class tools second, sub_agents last. If a non-sub_agent tool "
    "needs to consume sub_agent output (e.g., bash that reads a file the "
    "sub_agent produced), emit them in SEPARATE turns: sub_agent in "
    "turn N, the consumer in turn N+1.\n"
    "\n"
    "Use sequential single calls (one tool call per turn) when each task "
    "depends on the previous result. When you have N parallel results that "
    "share a structure or theme, consider calling reduce_subagent_results("
    "strategy=..., results=[...]) to compress them into a single message."
)

_PHASE3_HANDOFF_ADVISORY_TEXT = (
    "\n\n## Cross-Agent Handoff\n"
    "Sub-agents may emit request_handoff; the ToolResult final_text ends "
    "with a [HANDOFF_REQUEST] block (target/task/context_hint). You may "
    "(1) dispatch the suggested sub_agent — copy task VERBATIM so runtime "
    "propagates handoff_chain_id; (2) merge via reduce_subagent_results "
    "(audit records merged_from_chains); (3) ignore. Hop cap applies."
)

_PHASE3_HANDOFF_DISABLED_ADVISORY_TEXT = (
    "\n\n## Cross-Agent Handoff (administratively limited)\n"
    "Handoffs limited to chain length 1 — request_handoff fails at dispatch. "
    "DO NOT attempt to dispatch the suggested sub_agent. Treat sub-agents as "
    "terminal: when you receive a [HANDOFF_REQUEST] block, respond directly."
)


def _select_advisory_variant(inputs: PromptInputs) -> str | None:
    if inputs.subagent_registry_size <= 0:
        return None
    handoff_active = (
        inputs.handoff_enabled or inputs.any_manifest_has_can_handoff_to
    )
    if not handoff_active:
        return _SUBAGENT_ADVISORY_TEXT
    if inputs.max_handoff_chain_length >= 2:
        return _SUBAGENT_ADVISORY_TEXT + _PHASE3_HANDOFF_ADVISORY_TEXT
    return _SUBAGENT_ADVISORY_TEXT + _PHASE3_HANDOFF_DISABLED_ADVISORY_TEXT


def advisory_variant_label(inputs: PromptInputs) -> str:
    """Return one of A / B / C / D for the current advisory variant.

    A: registry empty (no advisory).
    B: registry non-empty + handoff disabled (Phase 1+2 only).
    C: handoff enabled + cap >= 2 (Phase 1+2 + Phase 3 enabled).
    D: handoff enabled + cap == 1 (Phase 1+2 + Phase 3 disabled-mode).
    """
    if inputs.subagent_registry_size <= 0:
        return "A"
    handoff_active = (
        inputs.handoff_enabled or inputs.any_manifest_has_can_handoff_to
    )
    if not handoff_active:
        return "B"
    if inputs.max_handoff_chain_length >= 2:
        return "C"
    return "D"


def subagent_advisory_section(inputs: PromptInputs) -> str | None:
    return _select_advisory_variant(inputs)


_TRUNCATION_PRIORITY = [
    "persona_appendix",
    "skills",
    "bootstrap",
    "l1_snapshot",
    "subagent_advisory",
    "workspace",
]


def enforce_system_budget(sections: list[PromptSection], budget: int) -> list[PromptSection]:
    total = sum(s.estimated_tokens for s in sections)
    if total <= budget:
        return sections

    overflow = total - budget
    result = list(sections)

    for priority_name in _TRUNCATION_PRIORITY:
        if overflow <= 0:
            break
        for i, section in enumerate(result):
            if section.name != priority_name or not section.truncatable:
                continue
            if section.estimated_tokens <= overflow:
                logger.warning(
                    "system_zone over budget: removed %s (%d tokens)",
                    section.name,
                    section.estimated_tokens,
                )
                overflow -= section.estimated_tokens
                result[i] = PromptSection(
                    name=section.name, text="", truncatable=section.truncatable
                )
            else:
                keep_tokens = max(0, section.estimated_tokens - overflow)
                truncated_text = truncate_to_tokens(section.text, keep_tokens)
                logger.warning(
                    "system_zone over budget: truncated %s from %d to %d tokens",
                    section.name,
                    section.estimated_tokens,
                    estimate_tokens(truncated_text),
                )
                result[i] = PromptSection(
                    name=section.name, text=truncated_text, truncatable=section.truncatable
                )
                overflow = 0
            break

    if overflow > 0:
        logger.warning(
            "system_zone still over budget by %d tokens "
            "after truncation (non-truncatable sections)",
            overflow,
        )

    return [s for s in result if s.text]


def build_frozen_prefix(
    inputs: PromptInputs,
    budget: int | None = None,
    *,
    bootstrap: str | None = None,
    l1_snapshot: str | None = None,
) -> SystemPromptResult:
    sections: list[PromptSection] = []

    identity_text = identity_section(inputs)
    if identity_text:
        sections.append(PromptSection(name="identity", text=identity_text, truncatable=False))

    if inputs.persona_appendix and inputs.persona_appendix.strip():
        sections.append(
            PromptSection(name="persona_appendix", text=inputs.persona_appendix, truncatable=True)
        )

    tools_text = tooling_section(inputs)
    if tools_text:
        sections.append(PromptSection(name="tools", text=tools_text, truncatable=False))

    skills_text = inputs.skills_prompt if inputs.skills_prompt else skills_section(inputs)
    if skills_text:
        sections.append(PromptSection(name="skills", text=skills_text, truncatable=True))

    ws_text = workspace_section(inputs)
    if ws_text:
        sections.append(PromptSection(name="workspace", text=ws_text, truncatable=True))

    advisory_text = subagent_advisory_section(inputs)
    if advisory_text:
        sections.append(
            PromptSection(name="subagent_advisory", text=advisory_text, truncatable=True)
        )

    if bootstrap:
        sections.append(PromptSection(name="bootstrap", text=bootstrap, truncatable=True))

    if l1_snapshot:
        sections.append(PromptSection(name="l1_snapshot", text=l1_snapshot, truncatable=True))

    if budget is not None:
        sections = enforce_system_budget(sections, budget)

    return SystemPromptResult.from_sections(sections)


async def build_per_turn_suffix(
    inputs: PromptInputs,
    hooks: HookRegistry | None = None,
    user_prompt: str | None = None,
) -> SystemPromptResult:
    sections: list[PromptSection] = []

    hook_prepend: str | None = None
    hook_append: str | None = None
    if hooks is not None:
        ctx = PromptBuildContext(
            session_id=inputs.session_id,
            workspace_id=inputs.workspace_id,
            agent_id=inputs.agent_id,
            available_tools=[name for name, _ in inputs.tools],
            prompt=user_prompt,
        )
        additions = await hooks.collect_prompt_additions(ctx)
        hook_prepend = additions.prepend
        hook_append = additions.append

    if hook_prepend:
        sections.append(PromptSection(name="hooks_prepend", text=hook_prepend, truncatable=True))

    sections.append(PromptSection(name="runtime", text=runtime_section(inputs), truncatable=True))

    if hook_append:
        sections.append(PromptSection(name="hooks_append", text=hook_append, truncatable=True))

    return SystemPromptResult.from_sections(sections)


async def build_system_prompt(
    inputs: PromptInputs,
    hooks: HookRegistry | None = None,
    user_prompt: str | None = None,
) -> str:
    hook_prepend: str | None = None
    hook_append: str | None = None
    if hooks is not None:
        ctx = PromptBuildContext(
            session_id=inputs.session_id,
            workspace_id=inputs.workspace_id,
            agent_id=inputs.agent_id,
            available_tools=[name for name, _ in inputs.tools],
            prompt=user_prompt,
        )
        additions = await hooks.collect_prompt_additions(ctx)
        hook_prepend = additions.prepend
        hook_append = additions.append

    base_sections: list[str | None] = [
        identity_section(inputs),
        tooling_section(inputs),
        inputs.skills_prompt if inputs.skills_prompt else skills_section(inputs),
        workspace_section(inputs),
        runtime_section(inputs),
    ]

    ordered: list[str] = []
    if hook_prepend:
        ordered.append(hook_prepend)
    for section in base_sections:
        if section:
            ordered.append(section)
    if hook_append:
        ordered.append(hook_append)

    return "\n\n".join(ordered)
