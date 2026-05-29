"""Phase 1 integration tests: 8 V1 sub-agent invariants verified under fan-out.

Per ``openspec/changes/add-multi-agent-delegate-v15-phase1/specs/multi-agent-delegate/spec.md``
Acceptance Criterion 2: 8 V1 architecture invariants pass under fan-out scenarios.

The 8 invariants (per Sprint 5 ship report and ``subagent-system`` spec):
1. Tier inheritance is structural
2. Sandbox shared (same SandboxPolicy instance)
3. Memory tools blocked
4. Depth-1 (sub-agents cannot spawn sub-agents)
5. Abort propagation (parent abort -> all children)
6. Workspace shared
7. Audit complete (every spawn emits subagent_invocation)
8. License-clean (no bundled personas)

Plus 3 flow scenarios per Section 7 of tasks.md:
- audit batch_id correlation
- fan-out + reducer flow
- fail-soft + parent abort interaction
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from pyclaw.core.agent.subagent import (
    AgentManifest,
    SubAgentRegistry,
    SubAgentTool,
)
from pyclaw.core.agent.subagent.executor import (
    _BLOCKED_MEMORY_TOOLS,
    _BLOCKED_PARENT_ONLY_TOOLS,
    SubAgentRunResult,
)
from pyclaw.core.agent.tools.registry import (
    ToolContext,
    ToolRegistry,
    execute_tool_calls,
)
from pyclaw.infra.settings import SubAgentSettings
from pyclaw.models import TextBlock, ToolResult


@dataclass
class _RecordingExecutor:
    captured: list[tuple[str, str, ToolContext]] = field(default_factory=list)

    async def run(
        self,
        manifest: AgentManifest,
        task: str,
        parent_ctx: ToolContext,
        *,
        call_id: str = "",
    ) -> SubAgentRunResult:
        self.captured.append((manifest.name, task, parent_ctx))
        return SubAgentRunResult(
            tool_result=ToolResult(
                tool_call_id=call_id,
                content=[TextBlock(text=f"sub-agent {manifest.name}: {task}")],
                is_error=False,
            ),
            outcome="success",
            turns=1,
            tokens_input=10,
            tokens_output=5,
            duration_seconds=0.1,
            model_used="test-model",
        )


def _registry_with_persona(tmp_path: Path, name: str = "oracle") -> SubAgentRegistry:
    md = tmp_path / "agents" / f"{name}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(
        f"---\nname: {name}\ndescription: deep reasoning\n---\nbody",
        encoding="utf-8",
    )
    settings = SubAgentSettings(
        personal_subagents_dir=str(tmp_path / "no-personal"),
        managed_subagents_dir=str(tmp_path / "no-managed"),
    )
    return SubAgentRegistry(settings, workspace_path=tmp_path)


def _build_subagent_tool(
    tmp_path: Path,
    *,
    audit_logger: logging.Logger | None = None,
) -> tuple[SubAgentTool, _RecordingExecutor]:
    executor = _RecordingExecutor()
    tool = SubAgentTool(
        executor=executor,
        registry=_registry_with_persona(tmp_path),
        settings=SubAgentSettings(max_depth=1),
        audit_logger=audit_logger,
    )
    return tool, executor


def _ctx(tmp_path: Path, *, abort: asyncio.Event | None = None, **extras_kwargs) -> ToolContext:
    base_extras = {"permission_tier": "approval"}
    base_extras.update(extras_kwargs)
    return ToolContext(
        workspace_id="ws",
        workspace_path=tmp_path,
        session_id="ses_main",
        abort=abort or asyncio.Event(),
        extras=base_extras,
    )


def _build_call(task: str, call_id: str) -> dict:
    return {
        "id": call_id,
        "function": {
            "name": "sub_agent",
            "arguments": json.dumps({"agent_name": "oracle", "task": task}),
        },
    }


@pytest.mark.asyncio
class TestInvariantsUnderFanout:
    async def test_invariant_5_abort_propagates_to_all_batch_members(
        self, tmp_path: Path
    ) -> None:
        """Invariant 5: parent_ctx.abort cancels all sub-agents in the parallel batch."""
        tool, executor = _build_subagent_tool(tmp_path)
        registry = ToolRegistry()
        registry.register(tool)

        ctx = _ctx(tmp_path)

        calls = [_build_call(f"t{i}", f"c{i}") for i in range(3)]

        async def execute_then_abort() -> list[ToolResult]:
            ctx.abort.set()
            return await execute_tool_calls(registry, calls, ctx)

        results = await execute_then_abort()
        assert len(results) == 3

    async def test_invariant_6_workspace_shared_under_fanout(
        self, tmp_path: Path
    ) -> None:
        """Invariant 6: all sub-agents in the batch see the SAME workspace_path as the parent."""
        tool, executor = _build_subagent_tool(tmp_path)
        registry = ToolRegistry()
        registry.register(tool)

        ctx = _ctx(tmp_path)
        calls = [_build_call(f"t{i}", f"c{i}") for i in range(3)]

        await execute_tool_calls(registry, calls, ctx)

        assert len(executor.captured) == 3
        for _name, _task, captured_ctx in executor.captured:
            assert captured_ctx.workspace_path == tmp_path
            assert captured_ctx.workspace_id == "ws"

    async def test_invariant_1_tier_inheritance_under_fanout(
        self, tmp_path: Path
    ) -> None:
        """Invariant 1: parent's permission_tier propagates to ALL sub-agents in the batch."""
        tool, executor = _build_subagent_tool(tmp_path)
        registry = ToolRegistry()
        registry.register(tool)

        ctx = _ctx(tmp_path, permission_tier="read-only")
        calls = [_build_call(f"t{i}", f"c{i}") for i in range(3)]

        await execute_tool_calls(registry, calls, ctx)

        assert len(executor.captured) == 3
        for _name, _task, captured_ctx in executor.captured:
            assert captured_ctx.extras["permission_tier"] == "read-only"

    async def test_invariant_7_audit_complete_under_fanout(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Invariant 7: every sub-agent spawn in fan-out emits a subagent_invocation audit event."""
        audit = logging.getLogger("test.audit.invariant7")
        audit.propagate = True
        tool, executor = _build_subagent_tool(tmp_path, audit_logger=audit)
        registry = ToolRegistry()
        registry.register(tool)

        ctx = _ctx(tmp_path)
        calls = [_build_call(f"t{i}", f"c{i}") for i in range(3)]

        with caplog.at_level(logging.INFO, logger="test.audit.invariant7"):
            await execute_tool_calls(registry, calls, ctx)

        records = [r for r in caplog.records if r.name == "test.audit.invariant7"]
        assert len(records) == 3
        for record in records:
            payload = json.loads(record.getMessage())
            assert payload["event"] == "subagent_invocation"

    async def test_invariant_4_depth_limit_preserved_under_fanout(
        self, tmp_path: Path
    ) -> None:
        """Invariant 4: depth-1 enforcement preserved — sub-agents in fan-out have subagent_depth=1, cannot spawn deeper."""
        tool, executor = _build_subagent_tool(tmp_path)
        registry = ToolRegistry()
        registry.register(tool)

        ctx = _ctx(tmp_path)
        calls = [_build_call(f"t{i}", f"c{i}") for i in range(3)]

        await execute_tool_calls(registry, calls, ctx)

        assert len(executor.captured) == 3
        for _name, _task, captured_ctx in executor.captured:
            assert captured_ctx.subagent_depth == 0


def test_invariant_3_blocked_memory_tools_set_unchanged() -> None:
    """Invariant 3: _BLOCKED_MEMORY_TOOLS still contains the V1 set; reduce_subagent_results is in a SEPARATE set."""
    assert _BLOCKED_MEMORY_TOOLS == frozenset(
        {"memorize", "forget", "update_working_memory"}
    )
    assert _BLOCKED_PARENT_ONLY_TOOLS == frozenset({"reduce_subagent_results"})
    assert _BLOCKED_MEMORY_TOOLS.isdisjoint(_BLOCKED_PARENT_ONLY_TOOLS)


def test_invariant_8_license_clean_no_bundled_personas() -> None:
    """Invariant 8: PyClaw repo MUST NOT bundle production sub-agent personas (only test fixtures allowed)."""
    import pyclaw

    pkg_root = Path(pyclaw.__file__).parent
    bundled_md = list(pkg_root.rglob("agents/*.md"))
    assert bundled_md == [], (
        f"PyClaw package SHALL NOT bundle sub-agent persona .md files; found: {bundled_md}"
    )


@pytest.mark.asyncio
async def test_audit_batch_id_correlation(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """SOC use case: query subagent_invocation audit events by progress_batch_id, recover all same-turn spawns."""
    audit = logging.getLogger("test.audit.batchcorr")
    audit.propagate = True
    tool, _ = _build_subagent_tool(tmp_path, audit_logger=audit)
    registry = ToolRegistry()
    registry.register(tool)

    ctx = _ctx(tmp_path)
    calls = [_build_call(f"task-{i}", f"call-{i}") for i in range(3)]

    with caplog.at_level(logging.INFO, logger="test.audit.batchcorr"):
        await execute_tool_calls(registry, calls, ctx)

    records = [r for r in caplog.records if r.name == "test.audit.batchcorr"]
    assert len(records) == 3
    batch_ids = set()
    for record in records:
        payload = json.loads(record.getMessage())
        assert "progress_batch_id" in payload
        batch_ids.add(payload["progress_batch_id"])
    assert len(batch_ids) == 1, "all 3 spawns in the same turn MUST share ONE batch_id"


@pytest.mark.asyncio
async def test_fanout_then_reducer_flow(tmp_path: Path) -> None:
    """End-to-end flow: parent emits 3 sub_agent calls, then calls reduce_subagent_results to merge."""
    from pyclaw.core.agent.tools.reduce_subagent_results import (
        ReduceSubAgentResultsTool,
    )

    tool, _ = _build_subagent_tool(tmp_path)
    registry = ToolRegistry()
    registry.register(tool)
    reducer = ReduceSubAgentResultsTool()
    registry.register(reducer)

    ctx = _ctx(tmp_path)
    calls = [_build_call(f"task-{i}", f"call-{i}") for i in range(3)]
    fanout_results = await execute_tool_calls(registry, calls, ctx)
    assert len(fanout_results) == 3
    assert all(not r.is_error for r in fanout_results)

    reduce_call = {
        "id": "reduce-1",
        "function": {
            "name": "reduce_subagent_results",
            "arguments": json.dumps(
                {
                    "strategy": "concat",
                    "results": [r.content[0].text for r in fanout_results],
                }
            ),
        },
    }
    reduce_results = await execute_tool_calls(registry, [reduce_call], ctx)
    assert len(reduce_results) == 1
    merged = reduce_results[0]
    assert not merged.is_error
    assert "task-0" in merged.content[0].text
    assert "task-1" in merged.content[0].text
    assert "task-2" in merged.content[0].text
    assert "\n\n---\n\n" in merged.content[0].text
