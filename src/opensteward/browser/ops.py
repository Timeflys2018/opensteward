"""浏览器的页面操作：把 CDP 的几个方法包成"人话操作"。

工具层不直接说 CDP——`BrowserOps` 承担协议细节（导航、取标题、取正文、截屏、列标签页），
工具只负责参数校验与把结果写成人能读的样子。这样单测可以用假 ops，真机用真 ops。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

from opensteward.browser.driver import CDPError, CDPSession
from opensteward.browser.session import BrowserSession

#: 正文默认截断长度：整页塞进回答会淹没结论。
BODY_LIMIT = 4000


@dataclass
class PageInfo:
    url: str
    title: str
    text: str
    truncated: bool
    total_length: int


class BrowserOps:
    """真实现：基于 CDP 会话。"""

    def __init__(self, session: BrowserSession) -> None:
        self._session = session

    async def _cdp(self) -> CDPSession:
        cdp = await self._session.ensure_started()
        await cdp.call("Page.enable", {})
        await cdp.call("Runtime.enable", {})
        return cdp

    async def navigate(
        self, url: str, *, timeout: float = 15.0  # noqa: ASYNC109
    ) -> PageInfo:
        cdp = await self._cdp()
        result = await cdp.call("Page.navigate", {"url": url}, timeout=timeout)
        if result.get("errorText"):
            raise CDPError("Page.navigate", str(result["errorText"]))
        return await self.read_page()

    async def read_page(self) -> PageInfo:
        cdp = await self._cdp()
        info = await cdp.call(
            "Runtime.evaluate",
            {
                "expression": (
                    "JSON.stringify({url: location.href, title: document.title,"
                    " text: (document.body && document.body.innerText) || ''})"
                ),
                "returnByValue": True,
            },
        )
        import json

        payload = json.loads(info["result"]["value"])
        text = str(payload.get("text") or "").strip()
        truncated = len(text) > BODY_LIMIT
        return PageInfo(
            url=str(payload.get("url") or ""),
            title=str(payload.get("title") or ""),
            text=text[:BODY_LIMIT],
            truncated=truncated,
            total_length=len(text),
        )

    async def find(self, selector: str) -> dict[str, Any] | None:
        cdp = await self._cdp()
        import json

        result = await cdp.call(
            "Runtime.evaluate",
            {
                "expression": (
                    "(() => { const el = document.querySelector(__SELECTOR__);"
                    " if (!el) return 'null';"
                    " return JSON.stringify({tag: el.tagName.toLowerCase(),"
                    " text: (el.innerText || el.value || '').slice(0, 500),"
                    " id: el.id || '', name: el.getAttribute('name') || '',"
                    " type: el.getAttribute('type') || ''}); })()"
                )
                .replace("__SELECTOR__", json.dumps(selector)),
                "returnByValue": True,
            },
        )
        value = result["result"].get("value")
        if not value or value == "null":
            return None
        parsed: dict[str, Any] = json.loads(value)
        return parsed

    async def windows(self) -> list[dict[str, Any]]:
        cdp = await self._cdp()
        result = await cdp.call("Target.getTargets", {})
        pages = []
        for info in result.get("targetInfos", []):
            if info.get("type") != "page":
                continue
            pages.append(
                {
                    "id": info.get("targetId", ""),
                    "url": info.get("url", ""),
                    "title": info.get("title", ""),
                    "attached": bool(info.get("attached")),
                }
            )
        return pages

    async def screenshot(self, *, full_page: bool = False) -> dict[str, Any]:
        cdp = await self._cdp()
        params: dict[str, Any] = {"format": "png"}
        if full_page:
            metrics = await cdp.call("Page.getLayoutMetrics", {})
            size = metrics.get("cssContentSize") or metrics.get("contentSize") or {}
            if size:
                params["captureBeyondViewport"] = True
                params["clip"] = {
                    "x": 0,
                    "y": 0,
                    "width": size.get("width", 1280),
                    "height": size.get("height", 720),
                    "scale": 1,
                }
        shot = await cdp.call("Page.captureScreenshot", params)
        data = base64.b64decode(shot["data"])
        path = self._session.shots.save(data)
        return {"path": str(path), "bytes": len(data)}


@dataclass
class FakePage:
    url: str = "about:blank"
    title: str = ""
    text: str = ""
