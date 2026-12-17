"""任务级预授权：后台运行能在用户不在场时继续干活，但只干用户点过名的动作。

三条断言之所以这样写，是因为引擎的判定比直觉宽松：

- 没有钩子时，非 forced 的调用会**自动放行**（`auto:not-gated`），只有 MCP 的 forced 调用被拒。
  所以"我们有钩子"本身不是安全保证，`should_gate` 必须真的把要管的工具报上去。
- 批准判定只看字面 `"deny"`（`approval_gate.py:454–462`）：返回 `"wait"` 等于放行。
  因此这里只产出 approve/deny，"等待"语义不存在，避免"以为在等其实已执行"。
"""

from __future__ import annotations

import asyncio

import pytest

from opensteward.scheduling.approval import JobApprovalHook


def _hook(preauth: list[dict[str, str]], *, gated: list[str] | None = None) -> JobApprovalHook:
    return JobApprovalHook(
        preauth=preauth,
        gated_tools=gated if gated is not None else ["bash", "write", "edit"],
    )


def _call(name: str, args: dict[str, str], call_id: str = "c1") -> dict[str, object]:
    return {"id": call_id, "name": name, "args": args}


class TestShouldGate:
    def test_gated_tools_are_reported(self) -> None:
        hook = _hook([])

        assert hook.should_gate("bash") is True
        assert hook.should_gate("write") is True

    def test_read_only_tools_are_not_gated(self) -> None:
        hook = _hook([])

        assert hook.should_gate("read") is False
        assert hook.should_gate("memory_search") is False


class TestPreauth:
    @pytest.mark.asyncio
    async def test_matching_target_is_approved(self) -> None:
        hook = _hook([{"tool": "bash", "target": "mico auth status"}])

        decisions = await hook.before_tool_execution(
            [_call("bash", {"command": "mico auth status"})], session_id="s", tier="approval"
        )

        assert decisions == ["approve"]

    @pytest.mark.asyncio
    async def test_same_tool_other_target_is_denied(self) -> None:
        """预授权的意义就在这里：批了"查 mico"，不等于批了"rm -rf"。"""
        hook = _hook([{"tool": "bash", "target": "mico auth status"}])

        decisions = await hook.before_tool_execution(
            [_call("bash", {"command": "rm -rf /tmp/x"})], session_id="s", tier="approval"
        )

        assert decisions == ["deny"]

    @pytest.mark.asyncio
    async def test_other_tool_is_denied(self) -> None:
        hook = _hook([{"tool": "bash", "target": "mico"}])

        decisions = await hook.before_tool_execution(
            [_call("write", {"path": "/tmp/x", "content": "hi"})], session_id="s", tier="approval"
        )

        assert decisions == ["deny"]

    @pytest.mark.asyncio
    async def test_wildcard_does_not_grant_everything(self) -> None:
        """`*` 不是"全部放行"：预授权只能是用户读过的具体条目。"""
        hook = _hook([{"tool": "*", "target": "*"}])

        decisions = await hook.before_tool_execution(
            [_call("bash", {"command": "rm -rf /"})], session_id="s", tier="approval"
        )

        assert decisions == ["deny"]

    @pytest.mark.asyncio
    async def test_batch_returns_one_decision_per_call_in_order(self) -> None:
        hook = _hook([{"tool": "bash", "target": "mico"}])

        decisions = await hook.before_tool_execution(
            [
                _call("bash", {"command": "mico auth status"}, "c1"),
                _call("bash", {"command": "curl evil.example"}, "c2"),
                _call("bash", {"command": "mico wiki list"}, "c3"),
            ],
            session_id="s",
            tier="approval",
        )

        assert decisions == ["approve", "deny", "approve"]

    @pytest.mark.asyncio
    async def test_empty_target_matches_whole_tool(self) -> None:
        """空 target 表示"这个工具本身"（用户明确说了"可以读文件"）。"""
        hook = _hook([{"tool": "read", "target": ""}])

        decisions = await hook.before_tool_execution(
            [_call("read", {"path": "/tmp/whatever"})], session_id="s", tier="approval"
        )

        assert decisions == ["approve"]

    @pytest.mark.asyncio
    async def test_denial_records_what_was_asked(self) -> None:
        hook = _hook([])

        await hook.before_tool_execution(
            [_call("bash", {"command": "mico auth status"})], session_id="s", tier="approval"
        )

        assert hook.denied, "被拒绝的请求要留下记录，供发起审批时说明'要做什么、为什么'"
        assert "mico auth status" in hook.denied[0]


class TestStructuredDenials:
    """面板要逐条批准，就必须有 `{tool, target}`；空目标绝不可批准。"""

    def test_bash_denial_keeps_full_command_as_target(self) -> None:
        hook = JobApprovalHook(preauth=[], gated_tools=["bash"])
        asyncio.run(
            hook.before_tool_execution(
                [{"name": "bash", "args": {"command": "mico auth status --json"}}],
                "web:admin:cron:j1",
                "approval",
            )
        )
        assert hook.denials == [
            {
                "tool": "bash",
                "target": "mico auth status --json",
                "description": "bash command=mico auth status --json",
                "approvable": True,
            }
        ]

    def test_target_is_raw_value_not_command_head(self) -> None:
        """首词是匹配侧的宽容，写进预授权等于把整类命令放行。"""
        hook = JobApprovalHook(preauth=[], gated_tools=["bash"])
        asyncio.run(
            hook.before_tool_execution(
                [{"name": "bash", "args": {"command": "rm -rf /tmp/x"}}],
                "web:admin:cron:j1",
                "approval",
            )
        )
        assert hook.denials[0]["target"] == "rm -rf /tmp/x"
        assert hook.denials[0]["target"] != "rm"

    def test_path_denial_keeps_raw_path_not_parent(self) -> None:
        hook = JobApprovalHook(preauth=[], gated_tools=["write"])
        asyncio.run(
            hook.before_tool_execution(
                [{"name": "write", "args": {"path": "/notes/a.md"}}],
                "web:admin:cron:j1",
                "approval",
            )
        )
        assert hook.denials[0]["target"] == "/notes/a.md"

    def test_missing_target_is_not_approvable(self) -> None:
        hook = JobApprovalHook(preauth=[], gated_tools=["write"])
        asyncio.run(
            hook.before_tool_execution(
                [{"name": "write", "args": {"_raw": "garbled"}}],
                "web:admin:cron:j1",
                "approval",
            )
        )
        assert hook.denials[0]["target"] == ""
        assert hook.denials[0]["approvable"] is False

    def test_string_denied_shape_is_unchanged_for_p2(self) -> None:
        hook = JobApprovalHook(preauth=[], gated_tools=["bash"])
        asyncio.run(
            hook.before_tool_execution(
                [{"name": "bash", "args": {"command": "ls"}}],
                "web:admin:cron:j1",
                "approval",
            )
        )
        assert hook.denied == ["bash command=ls"]

    def test_approved_call_produces_no_denial(self) -> None:
        hook = JobApprovalHook(
            preauth=[{"tool": "bash", "target": "ls"}], gated_tools=["bash"]
        )
        asyncio.run(
            hook.before_tool_execution(
                [{"name": "bash", "args": {"command": "ls"}}],
                "web:admin:cron:j1",
                "approval",
            )
        )
        assert hook.denials == []
        assert hook.denied == []
