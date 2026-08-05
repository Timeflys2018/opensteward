from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

import httpx
from markdownify import BeautifulSoup, markdownify

from unione.core.agent.tools.registry import ToolContext, error_result, text_result
from unione.infra.settings import WebFetchSettings
from unione.models import ToolResult

logger = logging.getLogger(__name__)

_TRUNCATION_MARKER = "\n\n…[truncated]…"
_NOISE_TAGS = ("script", "style", "noscript", "template")


class WebFetchTool:
    name = "web_fetch"
    description = (
        "Fetch a URL over HTTPS and return the response body converted to "
        "markdown. In-process, no subprocess. Suitable for read-only sessions: "
        "follows redirects, supports a timeout, and applies a scheme allowlist "
        "(default: https only). Returns truncated markdown when content "
        "exceeds the configured max_chars."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "Absolute URL to fetch (default scheme allowlist: https only)",
            },
            "max_chars": {
                "type": "integer",
                "description": (
                    "Maximum characters to return after markdown conversion. "
                    "Defaults to and is capped by WebFetchSettings.max_chars."
                ),
            },
        },
        "required": ["url"],
    }
    side_effect = False
    tool_class = "read"

    def __init__(self, settings: WebFetchSettings) -> None:
        self._settings = settings
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                follow_redirects=True,
                timeout=self._settings.timeout_seconds,
                max_redirects=10,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.get("_call_id", "")
        url = args.get("url")
        if not isinstance(url, str) or not url:
            return error_result(call_id, "web_fetch: 'url' is required")
        if context.abort.is_set():
            return error_result(call_id, "web_fetch: aborted")

        try:
            parsed = urlparse(url)
        except ValueError as exc:
            return error_result(call_id, f"web_fetch: invalid url: {exc}")

        if not parsed.scheme:
            return error_result(call_id, f"web_fetch: malformed url: {url!r}")

        if parsed.scheme not in self._settings.allowed_schemes:
            return error_result(
                call_id,
                f"web_fetch: scheme {parsed.scheme!r} not in allowed_schemes "
                f"{self._settings.allowed_schemes!r}",
            )

        if not parsed.netloc:
            return error_result(call_id, f"web_fetch: malformed url: {url!r}")

        if self._settings.allowed_domains:
            host = (parsed.hostname or "").lower()
            allowed = {d.lower() for d in self._settings.allowed_domains}
            if host not in allowed:
                return error_result(
                    call_id,
                    f"web_fetch: host {host!r} not in allowed_domains "
                    f"{sorted(allowed)!r}",
                )

        cap = self._settings.max_chars
        requested = args.get("max_chars")
        if isinstance(requested, int) and requested > 0:
            cap = min(cap, requested)

        client = self._get_client()
        try:
            response = await client.get(url)
        except httpx.TimeoutException:
            return error_result(
                call_id,
                f"web_fetch: timeout after {self._settings.timeout_seconds}s for {url!r}",
            )
        except httpx.ConnectError as exc:
            return error_result(call_id, f"web_fetch: connection error: {exc}")
        except httpx.HTTPError as exc:
            return error_result(call_id, f"web_fetch: http error: {exc}")

        if response.status_code >= 400:
            return error_result(
                call_id,
                f"web_fetch: HTTP {response.status_code} for {url!r}",
            )

        try:
            body = response.text
        except UnicodeDecodeError as exc:
            return error_result(call_id, f"web_fetch: decode error: {exc}")

        try:
            soup = BeautifulSoup(body, "html.parser")
            for tag_name in _NOISE_TAGS:
                for node in soup.find_all(tag_name):
                    node.decompose()
            md = markdownify(str(soup))
        except Exception as exc:  # markdownify can raise BeautifulSoup-derived exceptions
            logger.warning("web_fetch: markdownify failed on %s: %s", url, exc)
            md = body

        if not isinstance(md, str):
            md = str(md)
        md = md.strip()

        truncated = False
        if len(md) > cap:
            md = md[:cap]
            truncated = True

        if truncated:
            md = md + _TRUNCATION_MARKER

        return text_result(call_id, md)
