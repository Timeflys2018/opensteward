"""六个只读浏览器工具：打开、读、检索、定位、列页、截图。

首版刻意**只读**：点击与输入必须成对出现（点开表单 → 填 → 提交），拆成工具会让模型在中途
丢上下文，也容易在后台点错按钮。写入类动作留到 P3.1，配合更细的审批粒度一起做。

正文一律截断：整页文本塞进回答会淹没结论，而结论才是用户要的。
"""

from __future__ import annotations

from typing import Any

from opensteward.browser.driver import CDPError, CDPTimeoutError
from opensteward.browser.ops import BODY_LIMIT, BrowserOps
from zeyi.core.agent.tools.registry import ToolContext, error_result, text_result
from zeyi.models import ToolResult


class _BrowserTool:
    name = ""
    description = ""
    parameters: dict[str, Any] = {"type": "object", "properties": {}}
    side_effect = False
    tool_class = "read"

    def __init__(self, ops: BrowserOps) -> None:
        self._ops = ops

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:  # noqa: ARG002
        call_id = args.get("_call_id", "")
        try:
            return await self._run(call_id, args)
        except CDPTimeoutError as exc:
            return error_result(call_id, f"页面操作超时：{exc.method}")
        except CDPError as exc:
            return error_result(call_id, f"浏览器返回错误：{exc}")
        except Exception as exc:  # noqa: BLE001 - 浏览器是最容易出意外的一层
            return error_result(call_id, f"浏览器操作失败：{type(exc).__name__}: {exc}")

    async def _run(self, call_id: str, args: dict[str, Any]) -> ToolResult:
        raise NotImplementedError


class BrowserBrowse(_BrowserTool):
    name = "browser_browse"
    description = "打开一个网址并返回标题、最终 URL 与正文（过长会截断）。只读。"
    parameters = {
        "type": "object",
        "properties": {"url": {"type": "string", "description": "要打开的网址"}},
        "required": ["url"],
    }

    async def _run(self, call_id: str, args: dict[str, Any]) -> ToolResult:
        url = str(args.get("url") or "").strip()
        if not url:
            return error_result(call_id, "url 不能为空。")
        if not url.startswith(("http://", "https://", "file://", "data:")):
            return error_result(call_id, f"不支持的网址：{url}（需要 http/https/file/data）")
        page = await self._ops.navigate(url)
        lines = [f"标题：{page.title or '(无标题)'}", f"URL：{page.url}"]
        if page.text:
            lines.append("")
            lines.append(page.text)
            if page.truncated:
                lines.append(
                    f"\n（正文已截断：共 {page.total_length} 字符，显示前 {BODY_LIMIT} 个）"
                )
        else:
            lines.append("\n（页面没有可读正文）")
        return text_result(call_id, "\n".join(lines))


class BrowserOpen(_BrowserTool):
    name = "browser_open"
    description = "在当前浏览器里打开网址（或读取当前页）。只读。"
    parameters = {
        "type": "object",
        "properties": {"url": {"type": "string", "description": "留空则读取当前页"}},
    }

    async def _run(self, call_id: str, args: dict[str, Any]) -> ToolResult:
        url = str(args.get("url") or "").strip()
        if url:
            page = await self._ops.navigate(url)
        else:
            page = await self._ops.read_page()
        return text_result(call_id, f"{page.title or '(无标题)'}\n{page.url}")


class BrowserSearch(_BrowserTool):
    name = "browser_search"
    description = "在当前页面正文里检索关键词，返回命中次数与周围片段。只读。"
    parameters = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    }

    async def _run(self, call_id: str, args: dict[str, Any]) -> ToolResult:
        query = str(args.get("query") or "").strip()
        if not query:
            return error_result(call_id, "query 不能为空。")
        page = await self._ops.read_page()
        lowered = page.text.lower()
        needle = query.lower()
        count = lowered.count(needle)
        if count == 0:
            scope = f"已检索当前页 {page.total_length} 个字符"
            return text_result(call_id, f"没有在当前页面找到 {query!r}；{scope}。")
        snippets: list[str] = []
        start = 0
        while len(snippets) < 5:
            idx = lowered.find(needle, start)
            if idx < 0:
                break
            begin = max(0, idx - 60)
            end = min(len(page.text), idx + len(query) + 60)
            snippets.append("…" + page.text[begin:end].replace("\n", " ") + "…")
            start = idx + len(query)
        lines = [f"在《{page.title or page.url}》里找到 {count} 处 {query!r}："]
        lines.extend(f"- {s}" for s in snippets)
        if count > len(snippets):
            lines.append(f"（只显示前 {len(snippets)} 处）")
        return text_result(call_id, "\n".join(lines))


class BrowserFind(_BrowserTool):
    name = "browser_find"
    description = "按 CSS 选择器定位元素，返回标签、可见文本与 id/name/type。只读。"
    parameters = {
        "type": "object",
        "properties": {
            "selector": {"type": "string", "description": "CSS 选择器，例如 input[name=q]"}
        },
        "required": ["selector"],
    }

    async def _run(self, call_id: str, args: dict[str, Any]) -> ToolResult:
        selector = str(args.get("selector") or "").strip()
        if not selector:
            return error_result(call_id, "selector 不能为空。")
        found = await self._ops.find(selector)
        if found is None:
            return text_result(call_id, f"页面上没有找到匹配 {selector} 的元素。")
        bits = [f"<{found.get('tag')}>"]
        if found.get("id"):
            bits.append(f"id={found['id']}")
        if found.get("name"):
            bits.append(f"name={found['name']}")
        if found.get("type"):
            bits.append(f"type={found['type']}")
        text = str(found.get("text") or "").strip()
        detail = f"文本：{text}" if text else "（该元素没有可见文本）"
        return text_result(call_id, f"{' '.join(bits)}\n{detail}")


class BrowserWindows(_BrowserTool):
    name = "browser_windows"
    description = "列出浏览器里的标签页（id、标题、URL）。只读。"

    async def _run(self, call_id: str, args: dict[str, Any]) -> ToolResult:  # noqa: ARG002
        pages = await self._ops.windows()
        if not pages:
            return text_result(call_id, "浏览器里没有标签页。")
        lines = [f"共 {len(pages)} 个标签页："]
        for page in pages:
            lines.append(f"- {page['title'] or '(无标题)'}｜{page['url']}")
        return text_result(call_id, "\n".join(lines))


class BrowserScreenshot(_BrowserTool):
    name = "browser_screenshot"
    description = "把当前页面截成 PNG 存到数据根，返回路径与字节数。只读。"
    parameters = {
        "type": "object",
        "properties": {
            "full_page": {"type": "boolean", "description": "是否截整页（默认只截视口）"}
        },
    }

    async def _run(self, call_id: str, args: dict[str, Any]) -> ToolResult:
        shot = await self._ops.screenshot(full_page=bool(args.get("full_page")))
        return text_result(call_id, f"已截图：{shot['path']}（{shot['bytes']} 字节）")


def build_browser_tools(ops: BrowserOps) -> list[_BrowserTool]:
    return [
        BrowserBrowse(ops),
        BrowserOpen(ops),
        BrowserSearch(ops),
        BrowserFind(ops),
        BrowserWindows(ops),
        BrowserScreenshot(ops),
    ]
