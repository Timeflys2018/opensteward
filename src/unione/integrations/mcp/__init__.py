"""MCP (Model Context Protocol) client integration for Unione.

Connects Unione's agent to external MCP servers (filesystem, github, slack,
etc.) so their tools become indistinguishable from builtin tools at the runner
level. Reuses Sprint 1's permission tier system (:mod:`unione.core.hooks`)
without modification.

Public API:

* :class:`MCPClientManager` — owns the lifecycle of all configured servers.
  Constructed once per Unione process (in the FastAPI lifespan); started via
  :meth:`MCPClientManager.start_background` (non-blocking); attached to the
  runner's :class:`ToolRegistry` via :meth:`MCPClientManager.attach_and_register`
  (called from the agent factory hook).
* :class:`MCPToolAdapter` — implements the duck-typed
  :class:`unione.core.agent.tools.registry.Tool` Protocol; one per discovered
  remote tool. Carries dual names (``name`` canonical, ``_sdk_key`` for
  ``ClientSessionGroup.call_tool``).
* :class:`MCPServerDeadError` — raised by adapter ``execute()`` to signal a
  dead-server condition; caught inside ``_dispatch_single`` and converted
  into an error :class:`ToolResult` with a non-blocking
  ``_handle_server_death`` schedule.
* :class:`McpSettings`, :class:`McpServerConfig`, :class:`ServerStatus`,
  :class:`RestartResult`, :class:`ConnectionSummary` — Pydantic / dataclass
  types used in configuration, status reporting, and the ``/mcp`` slash
  command.

Architectural invariant: ``unione.core.*`` MUST NOT import from
``unione.integrations.mcp.*`` *except* for :class:`MCPServerDeadError`
(via :mod:`unione.integrations.mcp.errors`). Wiring is via the
``external_tool_registrar`` callback parameter on the agent factory and
duck-typing in the runner's per-call tier evaluation.
"""

from unione.integrations.mcp.adapter import MCPToolAdapter
from unione.integrations.mcp.errors import MCPServerDeadError
from unione.integrations.mcp.settings import McpServerConfig, McpSettings

__all__ = [
    "MCPServerDeadError",
    "MCPToolAdapter",
    "McpServerConfig",
    "McpSettings",
]
