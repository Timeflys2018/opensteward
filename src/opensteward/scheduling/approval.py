"""任务级预授权。

后台运行没有人可以点"同意"，所以放行依据必须是**用户建任务时读过并点名的动作**，
而不是"后台一律放行"。两条硬约束：

- `should_gate` 必须返回 True：引擎在钩子缺省时会静默放行非 forced 的调用
  （`auto:not-gated`），把"我们有钩子"当成安全保证是错的。
- 只产出 `approve`/`deny`：引擎只把字面 `"deny"` 当拒绝，返回 `"wait"` 等于放行
  （`approval_gate.py:454–462`）。"等待"在这里不存在，免得以为在等其实已执行。
"""

from __future__ import annotations

from typing import Any

from zeyi.core.hooks import ApprovalDecision, PermissionTier

#: 预授权目标对"命令"取整行匹配，对路径取整段匹配——不做模糊包含，
#: 否则 `mico` 这一条会把 `mico; rm -rf ~` 也放过去。
_TARGET_FIELDS = ("command", "path", "url", "to", "name", "query")


class JobApprovalHook:
    def __init__(self, *, preauth: list[dict[str, str]], gated_tools: list[str]) -> None:
        self._preauth = [p for p in preauth if p.get("tool") not in (None, "", "*")]
        self._gated = set(gated_tools)
        self.denied: list[str] = []
        #: 结构化的拒绝清单：面板要能逐条批准，就得有 `{tool, target}`，
        #: 而不是从 `denied` 那串描述里把参数猜回来。
        #: `target` 只取命中 `_TARGET_FIELDS` 的**原始参数值**，取不到就是空串，
        #: 而空串在 `_covers` 里等于"这个工具此后一律放行"——所以它同时标 `approvable=False`。
        self.denials: list[dict[str, object]] = []

    def should_gate(self, tool_name: str, ctx: Any = None) -> bool:  # noqa: ARG002
        return tool_name in self._gated

    async def before_tool_execution(
        self,
        tool_calls: list[dict[str, Any]],
        session_id: str,  # noqa: ARG002
        tier: PermissionTier,  # noqa: ARG002
    ) -> list[ApprovalDecision]:
        decisions: list[ApprovalDecision] = []
        for call in tool_calls:
            if self._covers(str(call.get("name") or ""), call.get("args") or {}):
                decisions.append("approve")
            else:
                self.denied.append(_describe(call))
                self.denials.append(_structured(call))
                decisions.append("deny")
        return decisions

    def _covers(self, tool: str, args: dict[str, Any]) -> bool:
        for entry in self._preauth:
            if entry.get("tool") != tool:
                continue
            target = str(entry.get("target") or "").strip()
            if not target:
                return True
            if target in _targets(args):
                return True
        return False


def _targets(args: dict[str, Any]) -> set[str]:
    """取出可用于比对的目标片段。命令取整行，路径取其本身与父目录前缀。"""
    found: set[str] = set()
    for key in _TARGET_FIELDS:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            found.add(value.strip())
    command = args.get("command")
    if isinstance(command, str):
        head = command.strip().split()[0] if command.strip() else ""
        if head:
            found.add(head)
    path = args.get("path")
    if isinstance(path, str):
        parts = path.strip().split("/")
        for i in range(1, len(parts)):
            prefix = "/".join(parts[:i])
            if prefix:
                found.add(prefix)
    return found


def _structured(call: dict[str, Any]) -> dict[str, object]:
    """把一次被拒调用压成面板能用的形状。

    `target` 的取值规则与 `_describe` 一致：命中 `_TARGET_FIELDS` 的原始值。
    绝不取父目录，也绝不取命令首词——那两个是**匹配侧**的宽容，
    写进预授权等于把放行范围悄悄放大到整类命令。
    """
    name = str(call.get("name") or "?")
    args = call.get("args") or {}
    target = ""
    for key in _TARGET_FIELDS:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            target = value.strip()
            break
    return {
        "tool": name,
        "target": target,
        "description": _describe(call),
        "approvable": bool(target),
    }


def _describe(call: dict[str, Any]) -> str:
    name = str(call.get("name") or "?")
    args = call.get("args") or {}
    detail = ""
    for key in _TARGET_FIELDS:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            detail = f"{key}={value.strip()}"
            break
    return f"{name} {detail}".strip()
