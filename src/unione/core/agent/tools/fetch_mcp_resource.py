from __future__ import annotations

import json
import logging
from typing import Any

from unione.core.agent.tools.registry import ToolContext, error_result, text_result
from unione.models import ToolResult

logger = logging.getLogger(__name__)


class FetchMcpResourceTool:
    name = "fetch_mcp_resource"
    description = (
        "Read a named resource from a connected MCP server. "
        "Use to fetch URI-addressable artifacts (files, PRs, queries) "
        "advertised under the server's `resources` interface. "
        "The server must be currently connected; use `/mcp list` to verify."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "server": {
                "type": "string",
                "description": "Configured MCP server name (e.g., 'filesystem', 'github')",
            },
            "uri": {
                "type": "string",
                "description": "MCP resource URI as advertised by the server",
            },
        },
        "required": ["server", "uri"],
    }
    side_effect = False
    tool_class = "read"

    def __init__(self, mcp_manager: Any) -> None:
        self._mcp_manager = mcp_manager

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.get("_call_id", "")
        server = args.get("server")
        uri = args.get("uri")
        if not isinstance(server, str) or not server:
            return error_result(call_id, "fetch_mcp_resource: 'server' is required")
        if not isinstance(uri, str) or not uri:
            return error_result(call_id, "fetch_mcp_resource: 'uri' is required")
        if context.abort.is_set():
            return error_result(call_id, "fetch_mcp_resource: aborted")

        configured = {s.name for s in self._mcp_manager.list_servers()}
        if server not in configured:
            return error_result(
                call_id,
                f"fetch_mcp_resource: server {server!r} not configured "
                f"(known: {sorted(configured)!r})",
            )

        session = self._mcp_manager.get_session(server)
        if session is None:
            return error_result(
                call_id,
                f"fetch_mcp_resource: server {server!r} not connected "
                f"(use /mcp list to check status, /mcp restart {server} to reconnect)",
            )

        try:
            response = await session.read_resource(uri)
        except Exception as exc:
            logger.warning(
                "fetch_mcp_resource: server=%s uri=%s error=%s",
                server,
                uri,
                exc,
            )
            return error_result(
                call_id,
                f"fetch_mcp_resource: server {server!r} error reading {uri!r}: "
                f"{type(exc).__name__}: {exc}",
            )

        contents = getattr(response, "contents", None) or []
        if not contents:
            return text_result(call_id, "")

        text_parts: list[str] = []
        for item in contents:
            text = getattr(item, "text", None)
            if text:
                text_parts.append(text)
                continue
            blob = getattr(item, "blob", None)
            if blob:
                text_parts.append(
                    f"[binary blob, mimeType={getattr(item, 'mimeType', 'unknown')!r}, "
                    f"length={len(blob)}]"
                )
                continue
            text_parts.append(json.dumps(_safe_dump(item), ensure_ascii=False))

        return text_result(call_id, "\n\n".join(text_parts))


def _safe_dump(item: Any) -> dict[str, Any]:
    if hasattr(item, "model_dump"):
        try:
            return item.model_dump(mode="json")
        except Exception:
            pass
    return {"repr": repr(item)}
