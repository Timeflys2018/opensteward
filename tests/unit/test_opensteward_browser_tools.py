"""六个只读浏览器工具：参数校验、结果格式、"说清楚"。

重点不是"调通了 CDP"，而是模型拿到输出能不能自己判断下一步。所以断言里包含
"没找到元素要说没找到"、"截断要标注原长度"、"不支持的协议要拒绝"这类话术。
"""

from __future__ import annotations

import pytest

from opensteward.browser.driver import CDPError
from opensteward.browser.ops import BODY_LIMIT, PageInfo
from opensteward.tools.browser import build_browser_tools


class FakeOps:
    def __init__(self) -> None:
        self.page = PageInfo(
            url="https://example.com/", title="示例页", text="hello world hello", truncated=False,
            total_length=17,
        )
        self.navigated: list[str] = []
        self.shots = 0

    async def navigate(self, url: str, *, timeout: float = 15.0) -> PageInfo:  # noqa: ARG002
        self.navigated.append(url)
        if url == "https://boom.test/":
            raise CDPError("Page.navigate", "Cannot navigate", code=-32000)
        return self.page

    async def read_page(self) -> PageInfo:
        return self.page

    async def find(self, selector: str):
        if selector == "#q":
            return {"tag": "input", "text": "", "id": "q", "name": "q", "type": "text"}
        return None

    async def windows(self):
        return [
            {"id": "t1", "url": "https://example.com/", "title": "示例页", "attached": True},
            {"id": "t2", "url": "about:blank", "title": "", "attached": False},
        ]

    async def screenshot(self, *, full_page: bool = False):  # noqa: ARG002
        self.shots += 1
        return {"path": "/tmp/shots/shot-1.png", "bytes": 1234}


class Ctx:
    user_id = "admin"
    session_id = "web:admin:main"


def _tools(ops: FakeOps | None = None) -> tuple[dict, FakeOps]:
    ops = ops or FakeOps()
    return {t.name: t for t in build_browser_tools(ops)}, ops


async def _call(tools: dict, name: str, **args) -> str:
    result = await tools[name].execute({"_call_id": "c1", **args}, Ctx())
    return result.content[0].text


class TestBrowse:
    @pytest.mark.asyncio
    async def test_returns_title_url_and_text(self) -> None:
        tools, ops = _tools()

        out = await _call(tools, "browser_browse", url="https://example.com/")

        assert "示例页" in out
        assert "https://example.com/" in out
        assert "hello world" in out
        assert ops.navigated == ["https://example.com/"]

    @pytest.mark.asyncio
    async def test_marks_truncation_with_original_length(self) -> None:
        ops = FakeOps()
        ops.page = PageInfo(
            url="https://x.test/", title="长页", text="x" * BODY_LIMIT, truncated=True,
            total_length=99999,
        )
        tools, _ = _tools(ops)

        out = await _call(tools, "browser_browse", url="https://x.test/")

        assert "已截断" in out
        assert "99999" in out

    @pytest.mark.asyncio
    async def test_rejects_unsupported_scheme(self) -> None:
        tools, ops = _tools()

        out = await _call(tools, "browser_browse", url="javascript:alert(1)")

        assert "不支持" in out
        assert ops.navigated == [], "非法网址不该真的去导航"

    @pytest.mark.asyncio
    async def test_cdp_error_is_reported_readably(self) -> None:
        tools, _ = _tools()

        out = await _call(tools, "browser_browse", url="https://boom.test/")

        assert "浏览器返回错误" in out
        assert "Cannot navigate" in out


class TestSearchAndFind:
    @pytest.mark.asyncio
    async def test_search_counts_and_snippets(self) -> None:
        tools, _ = _tools()

        out = await _call(tools, "browser_search", query="hello")

        assert "2 处" in out
        assert "…" in out

    @pytest.mark.asyncio
    async def test_search_miss_states_the_scope(self) -> None:
        tools, _ = _tools()

        out = await _call(tools, "browser_search", query="不存在")

        assert "没有" in out
        assert "17" in out, "无命中也要说清检索了多少内容"

    @pytest.mark.asyncio
    async def test_find_returns_attributes(self) -> None:
        tools, _ = _tools()

        out = await _call(tools, "browser_find", selector="#q")

        assert "<input>" in out
        assert "id=q" in out
        assert "type=text" in out

    @pytest.mark.asyncio
    async def test_find_miss_is_explicit(self) -> None:
        tools, _ = _tools()

        out = await _call(tools, "browser_find", selector=".nope")

        assert "没有找到" in out


class TestWindowsAndShot:
    @pytest.mark.asyncio
    async def test_windows_lists_tabs(self) -> None:
        tools, _ = _tools()

        out = await _call(tools, "browser_windows")

        assert "共 2 个标签页" in out
        assert "示例页" in out

    @pytest.mark.asyncio
    async def test_screenshot_reports_path_and_size(self) -> None:
        tools, ops = _tools()

        out = await _call(tools, "browser_screenshot")

        assert "/tmp/shots/shot-1.png" in out
        assert "1234" in out
        assert ops.shots == 1


class TestToolSurface:
    def test_all_six_are_read_only(self) -> None:
        tools, _ = _tools()

        assert set(tools) == {
            "browser_browse",
            "browser_open",
            "browser_search",
            "browser_find",
            "browser_windows",
            "browser_screenshot",
        }
        assert all(t.side_effect is False for t in tools.values()), (
            "首版只读——写入类动作不该出现在工具面，否则后台任务可能在没人看着时改页面状态"
        )
