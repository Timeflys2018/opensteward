"""三个记忆工具：memory_search / memory_get / memory_explain。

只在解析到**所有者作用域**的会话里可用。非所有者账号与未纳入作用域的渠道（飞书等）
一律返回明确的不可用原因——不是空结果：空结果会被模型读成"我没有关于你的记忆"。

诚实边界：底层 `MemoryEntry` 没有"被哪条记忆替代"的链，所以 explain 只报告既有字段。
"""

from __future__ import annotations

import datetime
from typing import Any

from zeyi.core.agent.tools.registry import ToolContext, error_result, text_result
from zeyi.memory_scope import OwnerSpec, memory_scope_of
from zeyi.models import ToolResult

_PREVIEW_CHARS = 120
_UNAVAILABLE_GUEST = "当前会话无个人记忆（非所有者账号的作用域是隔离的）"
_UNAVAILABLE_LEGACY = "当前会话无个人记忆（该渠道的记忆语义尚未纳入本产品的所有者作用域）"
_UNAVAILABLE_NO_OWNER = "当前会话无个人记忆（尚未配置所有者）"


def _format_ts(ts: float | None) -> str:
    if ts is None:
        return "—"
    try:
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except (OSError, ValueError):
        return "—"


def _strong_match(query: str, content: str) -> bool:
    """强匹配：包含，或字符二元组 Jaccard ≥ 0.6。宁严勿松——猜错就是删错。"""
    needle = "".join(query.split())
    haystack = "".join(content.split())
    if not needle or not haystack:
        return False
    if needle in haystack or haystack in needle:
        return True
    left = {haystack[i : i + 2] for i in range(len(haystack) - 1)} or {haystack}
    right = {needle[i : i + 2] for i in range(len(needle) - 1)} or {needle}
    return len(left & right) / len(left | right) >= 0.6


def _preview(content: str, limit: int = _PREVIEW_CHARS) -> str:
    cleaned = content.replace("\n", " ").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "…"


class _ScopedMemoryTool:
    name = ""
    description = ""
    parameters: dict[str, Any] = {"type": "object", "properties": {}}
    side_effect = False
    tool_class = "read"

    def __init__(self, memory_store: Any, *, owner: OwnerSpec | None = None) -> None:
        self._memory_store = memory_store
        self._owner = owner

    def _owner_key(self, context: ToolContext) -> tuple[str | None, str]:
        if self._owner is None:
            return None, _UNAVAILABLE_NO_OWNER
        try:
            scope = memory_scope_of(context.session_id, owner=self._owner)
        except (TypeError, ValueError):
            return None, _UNAVAILABLE_LEGACY
        if scope.kind == "personal":
            return scope.key, ""
        if scope.kind == "guest":
            return None, _UNAVAILABLE_GUEST
        return None, _UNAVAILABLE_LEGACY

    async def _find(self, key: str, entry_id: str) -> Any | None:
        wanted = entry_id.strip()
        if not wanted:
            return None

        try:
            entries = await self._memory_store.index_get(key)
        except Exception:
            entries = []
        for entry in entries:
            if entry.id == wanted or entry.id.startswith(wanted):
                return entry

        # 自动抽取的事实落在 facts 表，`index_get` 看不到；按 ID 直接查表。
        # 不补这一刀，"用户说别记这个"会拿着正确的 ID 却删不掉（真机踩过）。
        return await self._find_in_tables(key, wanted)

    async def _find_in_tables(self, key: str, wanted: str) -> Any | None:
        import asyncio

        backend = getattr(self._memory_store, "_sqlite", None)
        get_conn = getattr(backend, "_get_conn", None)
        if get_conn is None:
            return None
        try:
            conn = await get_conn(key)
        except Exception:  # noqa: BLE001
            return None

        def _lookup() -> tuple[str, str] | None:
            for table in ("facts", "procedures"):
                try:
                    rows = list(
                        conn.execute(
                            f"SELECT id, content FROM {table} WHERE id LIKE ?", (f"{wanted}%",)
                        )
                    )
                except Exception:  # noqa: BLE001 - 表不存在就跳过
                    continue
                if len(rows) == 1:
                    return str(rows[0][0]), str(rows[0][1])
            return None

        found = await asyncio.to_thread(_lookup)
        if found is None:
            return None
        from zeyi.storage.memory.base import MemoryEntry

        return MemoryEntry(
            id=found[0], layer="L2", type="fact", content=found[1], created_at=0, updated_at=0
        )


class MemorySearchTool(_ScopedMemoryTool):
    name = "memory_search"
    description = (
        "检索用户长期记住的个人事实与流程。"
        " 当用户问起他过去说过的事、偏好或约定时使用；可用 layer 限定某一记忆层。"
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "检索词"},
            "layer": {
                "type": "string",
                "description": "只查某一层（L2 事实 / L3 流程），省略则查全部",
            },
            "limit": {"type": "integer", "description": "返回条数上限，默认 5"},
        },
        "required": ["query"],
    }

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.get("_call_id", "")
        key, unavailable = self._owner_key(context)
        if key is None:
            return text_result(call_id, unavailable)

        query = str(args.get("query") or "").strip()
        if not query:
            return error_result(call_id, "memory_search: query 不能为空")

        layer = args.get("layer")
        layers = [str(layer)] if layer else None
        raw_limit = args.get("limit")
        limit = int(raw_limit) if isinstance(raw_limit, int) and raw_limit > 0 else 5

        try:
            entries = await self._memory_store.search(key, query, layers=layers, limit=limit)
        except Exception as exc:
            return error_result(call_id, f"memory_search: 检索失败: {exc}")

        if not entries:
            return text_result(call_id, f"没有找到与「{query}」相关的个人记忆")

        lines = [f"找到 {len(entries)} 条个人记忆："]
        for entry in entries:
            lines.append(
                f"- [{entry.layer}] {entry.id[:8]} · {_format_ts(entry.updated_at)} · "
                f"{_preview(entry.content)}"
            )
        return text_result(call_id, "\n".join(lines))


class MemoryGetTool(_ScopedMemoryTool):
    name = "memory_get"
    description = (
        "按记忆标识读取一条个人记忆的完整内容。"
        " 标识取自 memory_search 结果里的 8 位短 ID；不存在时明确返回未找到。"
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "entry_id": {"type": "string", "description": "记忆的 8 位短 ID 或完整 ID"}
        },
        "required": ["entry_id"],
    }

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.get("_call_id", "")
        key, unavailable = self._owner_key(context)
        if key is None:
            return text_result(call_id, unavailable)

        entry_id = str(args.get("entry_id") or "").strip()
        if not entry_id:
            return error_result(call_id, "memory_get: entry_id 不能为空")

        entry = await self._find(key, entry_id)
        if entry is None:
            return error_result(call_id, f"未找到记忆：{entry_id}")
        return text_result(call_id, f"[{entry.layer}] {entry.id}\n{entry.content}")


class MemoryExplainTool(_ScopedMemoryTool):
    name = "memory_explain"
    description = (
        "解释一条个人记忆的来源：它属于哪一层、来自哪次会话、何时创建与更新、被用过几次。"
        " 用于回答用户「你怎么知道的」；底层没有替代链信息，所以不提供。"
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "entry_id": {"type": "string", "description": "记忆的 8 位短 ID 或完整 ID"}
        },
        "required": ["entry_id"],
    }

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.get("_call_id", "")
        key, unavailable = self._owner_key(context)
        if key is None:
            return text_result(call_id, unavailable)

        entry_id = str(args.get("entry_id") or "").strip()
        if not entry_id:
            return error_result(call_id, "memory_explain: entry_id 不能为空")

        entry = await self._find(key, entry_id)
        if entry is None:
            return error_result(call_id, f"未找到记忆：{entry_id}")

        lines = [
            f"记忆 {entry.id[:8]} 的来源：",
            f"- 所在层：{entry.layer}",
            f"- 来源会话：{entry.source_session_id or '—'}",
            f"- 创建时间：{_format_ts(entry.created_at)}",
            f"- 更新时间：{_format_ts(entry.updated_at)}",
            f"- 最近使用：{_format_ts(entry.last_used_at)}",
            f"- 使用次数：{entry.use_count}",
            f"- 状态：{entry.status}",
        ]
        return text_result(call_id, "\n".join(lines))




class MemoryForgetTool(_ScopedMemoryTool):
    name = "memory_forget"
    description = (
        "删除用户的一条个人事实记忆。当用户说\"别记这个\"\"把刚才那条删掉\"时使用。"
        "可给 entry_id（memory_search 返回的短 ID），或给 query 按内容删除。"
        "删除后不可恢复；一次只删一条，多条命中会列出来让你确认。"
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "entry_id": {"type": "string", "description": "记忆的 8 位短 ID 或完整 ID"},
            "query": {"type": "string", "description": "按内容定位（与 entry_id 二选一）"},
        },
    }
    side_effect = True
    tool_class = "write"

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.get("_call_id", "")
        key, unavailable = self._owner_key(context)
        if key is None:
            return text_result(call_id, unavailable)

        entry_id = str(args.get("entry_id") or "").strip()
        query = str(args.get("query") or "").strip()
        if not entry_id and not query:
            return error_result(call_id, "memory_forget: 需要 entry_id 或 query 之一")

        if entry_id:
            entry = await self._find(key, entry_id)
            if entry is None:
                return text_result(call_id, f"没有找到 ID 为 {entry_id} 的记忆，未删除任何内容。")
            return await self._delete(call_id, key, entry)

        try:
            matches = await self._memory_store.search(key, query, layers=["L2"], limit=10)
        except Exception as exc:  # noqa: BLE001
            return error_result(call_id, f"memory_forget: 检索失败: {exc}")

        # 检索是模糊的（同一句话可能命中六条），所以先收敛成强匹配：
        # 内容包含查询词，或与查询词高度相似。只有唯一强匹配才动手删——猜错就是删错。
        strong = [e for e in matches if _strong_match(query, e.content)]
        if not strong:
            return text_result(
                call_id,
                f"没有找到与「{query}」足够接近的个人记忆，未删除任何内容。",
            )
        if len(strong) > 1:
            lines = [f"「{query}」有 {len(strong)} 条高度相关，请确认删哪一条（用 entry_id）："]
            for entry in strong:
                lines.append(f"- {entry.id[:8]} · {_preview(entry.content)}")
            return text_result(call_id, "\n".join(lines))
        return await self._delete(call_id, key, strong[0])

    async def _delete(self, call_id: str, key: str, entry: Any) -> ToolResult:
        try:
            await self._memory_store.delete(key, entry.id)
        except Exception as exc:  # noqa: BLE001
            return error_result(call_id, f"memory_forget: 删除失败: {exc}")
        return text_result(call_id, f"已删除：{_preview(entry.content)}")



MEMORY_TOOLS = (MemorySearchTool, MemoryGetTool, MemoryExplainTool, MemoryForgetTool)

__all__ = [
    "MEMORY_TOOLS",
    "MemoryExplainTool",
    "MemoryGetTool",
    "MemorySearchTool",
]
