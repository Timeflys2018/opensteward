"""`skill_search`：在可用技能里按关键词检索。

三条口径：

- 不返回**不可用**的技能——返回了等于承诺它能用。
- 空结果必须说明**为什么**空：没配置导出、配置了读不出、配置了但没有可用技能，
  这三种的下一步完全不同。
- 不进入提示词的技能仍可被检索到，带 `disabled` 标记：检索是模型主动查询，和
  "默认塞进提示词"不是一回事。
"""

from __future__ import annotations

from typing import Any

from zeyi.core.agent.tools.registry import ToolContext, text_result
from zeyi.models import ToolResult

_UNCONFIGURED = (
    "未配置技能导出目录。在 opensteward.json 里设置 skills_dirs，"
    "或设置环境变量 OPENSTEWARD_SKILLS_DIRS 指向 Muse 导出目录。"
)
_NO_USABLE = "已配置技能导出目录，但当前没有可用技能（分级报告里可以看到每个技能为什么不可用）。"


class SkillSearchTool:
    name = "skill_search"
    description = (
        "在可用技能里按关键词检索，返回名称、级别、简介与文件路径。"
        "不可用的技能不会出现在结果里。"
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "关键词，匹配技能名/说明/目录名"},
        },
        "required": ["query"],
    }
    side_effect = False
    tool_class = "read"

    def __init__(
        self,
        provider: Any = None,
        *,
        configured: bool = True,
        source_error: str | None = None,
        report_error: str | None = None,
        state: Any = None,
    ) -> None:
        self._provider = provider
        self._state = state
        self._configured = configured
        self._source_error = source_error
        self._report_error = report_error

    def _flag(self, name: str, fallback: Any) -> Any:
        """运行期状态优先：报告可能在上一次查询之后才写失败。"""
        if self._state is None:
            return fallback
        return getattr(self._state, name, fallback)

    def search(self, query: str) -> dict[str, Any]:
        rows = self._usable_rows()
        needle = (query or "").strip().lower()

        hits = [row for row in rows if not needle or needle in self._haystack(row)]
        results = [self._shape(row) for row in hits]

        note = None
        if not results:
            note = self._empty_note(len(rows), query)

        degraded = None
        report_error = self._flag("report_error", self._report_error)
        if report_error:
            degraded = f"分级报告不可写（{report_error}）：检索结果可能不完整"

        return {"results": results, "note": note, "degraded": degraded}

    def _usable_rows(self) -> list[dict[str, Any]]:
        if self._provider is None:
            return []
        rows = self._provider.report_rows()
        return [row for row in rows if row.get("level") != "unavailable"]

    @staticmethod
    def _haystack(row: dict[str, Any]) -> str:
        parts = [
            str(row.get("name") or ""),
            str(row.get("dir") or ""),
            str(row.get("description") or ""),
        ]
        return " ".join(parts).lower()

    @staticmethod
    def _shape(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": row.get("name"),
            "level": row.get("level"),
            "description": row.get("description") or "",
            "file_path": row.get("file_path") or "",
            "disabled": not bool(row.get("in_prompt", True)),
        }

    def _empty_note(self, scope: int, query: str) -> str:
        if not self._flag("configured", self._configured):
            return _UNCONFIGURED
        source_error = self._flag("source_error", self._source_error)
        if source_error:
            return f"技能导出目录读不出：{source_error}"
        if scope == 0:
            return _NO_USABLE
        return f"没有匹配 {query!r} 的技能；已检索 {scope} 个可用技能。"

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:  # noqa: ARG002
        query = str(args.get("query") or "").strip()
        payload = self.search(query)
        lines: list[str] = []
        for row in payload["results"]:
            flag = "（不进入默认提示词）" if row["disabled"] else ""
            lines.append(
                f"- {row['name']}[{row['level']}]{flag}：{row['description']}\n"
                f"  路径：{row['file_path']}"
            )
        if not lines:
            lines.append(payload["note"] or "没有匹配的技能。")
        if payload["degraded"]:
            lines.append(payload["degraded"])
        return text_result(args.get("_call_id", ""), "\n".join(lines))
