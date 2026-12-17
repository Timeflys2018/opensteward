"""`connector_search`：让模型能查到"现在有哪些连接器、能不能用、缺什么"。

关键是把不可用状态与原因摆在**同一层**：模型不该调完之后才发现某个连接器其实
没装。文档路径也一并给出，因为连接器的用法写在 `CONNECTOR.md` 里，模型拿到路径
就能直接读。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from opensteward.connectors.registry import ConnectorProblem, ConnectorSpec, describe
from zeyi.core.agent.tools.registry import ToolContext, text_result
from zeyi.models import ToolResult

_EMPTY_NOTE = (
    "尚未登记任何连接器。新增方式：在数据根下的 connectors/<id>/ 放 CONNECTOR.md "
    "（中文操作说明）与 connector.yaml（id/title/description/status/bins/env/capabilities）。"
)


class ConnectorSearchTool:
    name = "connector_search"
    description = (
        "列出本次可用的连接器：id、说明、是否可用、不可用原因、操作说明路径。"
        "不带参数列全部；带关键词按 id/标题/描述/能力过滤。"
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "关键词；留空则列出全部"},
        },
    }
    side_effect = False
    tool_class = "read"

    def __init__(
        self,
        specs: list[ConnectorSpec] | None = None,
        problems: list[ConnectorProblem] | None = None,
        config: Mapping[str, Any] | Callable[[], Mapping[str, Any]] | None = None,
    ) -> None:
        self._specs = list(specs or [])
        self._problems = list(problems or [])
        # 可调用：用户在设置界面改完立刻要能看到新结论。持有启动时那份快照的话，
        # "保存后即可用"就是假的——界面说可用，模型调工具时仍报缺配置。
        self._config = config if callable(config) else dict(config or {})

    def _current_config(self) -> dict[str, Any]:
        return dict(self._config()) if callable(self._config) else self._config

    def list_connectors(self, query: str = "") -> dict[str, Any]:
        needle = (query or "").strip().lower()
        config = self._current_config()
        rows: list[dict[str, Any]] = []
        for spec in self._specs:
            if needle and not self._matches(spec, needle):
                continue
            rows.append(describe(spec, config))

        note = None
        if not self._specs:
            note = _EMPTY_NOTE
        elif not rows:
            note = f"没有匹配 {query!r} 的连接器；已检索 {len(self._specs)} 个已登记连接器。"
        return {"connectors": rows, "note": note}

    @staticmethod
    def _matches(spec: ConnectorSpec, needle: str) -> bool:
        haystack = " ".join(
            [spec.id, spec.title, spec.description, *(c.name for c in spec.capabilities)]
        ).lower()
        return needle in haystack

    def describe_problems(self) -> str:
        if not self._problems:
            return ""
        return "；".join(f"{p.dir}: {p.reason}" for p in self._problems)

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:  # noqa: ARG002
        payload = self.list_connectors(str(args.get("query") or ""))
        lines: list[str] = []
        for row in payload["connectors"]:
            state = "可用" if row["available"] else f"不可用（{row['unavailable_reason']}）"
            caps = "、".join(
                c["name"] if c["available"] else f"{c['name']}[不可用:{c['reason']}]"
                for c in row["capabilities"]
            ) or "未标注"
            # 可用且声明了命令时把命令摆在结果里：模型据此直接拼调用，不用猜前缀。
            usage = f"\n  调用：{row['cli']}" if row["available"] and row["cli"] else ""
            lines.append(
                f"- {row['id']}（{row['title']}）：{state}\n"
                f"  说明：{row['description'] or '—'}\n"
                f"  能力：{caps}{usage}\n"
                f"  文档：{row['doc_path']}"
            )
        if not lines:
            lines.append(payload["note"] or "没有连接器。")
        problems = self.describe_problems()
        if problems:
            lines.append(f"登记问题：{problems}")
        return text_result(args.get("_call_id", ""), "\n".join(lines))
