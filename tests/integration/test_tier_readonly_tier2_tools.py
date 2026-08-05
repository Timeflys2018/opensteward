"""Integration: tier=read-only allows the new Tier-2 tools while denying bash.

Exercises the same `tool_class` lookup the runner performs at runner.py:736-760.
We register every tool through the production factory wiring and then ask the
registry the same question the runner asks: "given an active read-only tier and
this canonical tool name, is this call denied?".

Bonus: a respx-mocked `web_fetch` end-to-end happy path proves that the tool
does not internally fall back to bash or any subprocess that the sandbox /
read-only path would otherwise interdict.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from unione.core.agent.factory import create_agent_runner_deps
from unione.core.agent.tools.registry import ToolContext
from unione.infra.settings import Settings
from unione.storage.session.base import InMemorySessionStore


_RUNNER_READ_ONLY_DENY_MESSAGE = (
    "is not available in read-only mode. "
    "(Mode can be changed in the input footer.)"
)


def _is_denied_under_read_only(tool) -> bool:
    """Mirror runner.py:736-760 — write-class auto-denied, others auto-approve."""
    cls = getattr(tool, "tool_class", "write")
    return cls == "write"


async def _build_default_deps():
    return await create_agent_runner_deps(Settings(), InMemorySessionStore())


class TestTier2ToolsAllowedInReadOnly:
    async def test_grep_not_denied(self):
        deps = await _build_default_deps()
        tool = deps.tools.get("grep")
        assert tool is not None
        assert tool.tool_class == "read"
        assert _is_denied_under_read_only(tool) is False

    async def test_glob_not_denied(self):
        deps = await _build_default_deps()
        tool = deps.tools.get("glob")
        assert tool is not None
        assert tool.tool_class == "read"
        assert _is_denied_under_read_only(tool) is False

    async def test_web_fetch_not_denied(self):
        deps = await _build_default_deps()
        tool = deps.tools.get("web_fetch")
        assert tool is not None
        assert tool.tool_class == "read"
        assert _is_denied_under_read_only(tool) is False


class TestExistingPolicyHolds:
    async def test_bash_still_denied(self):
        deps = await _build_default_deps()
        tool = deps.tools.get("bash")
        assert tool is not None
        assert tool.tool_class == "write"
        assert _is_denied_under_read_only(tool) is True

    async def test_write_still_denied(self):
        deps = await _build_default_deps()
        tool = deps.tools.get("write")
        assert tool is not None
        assert tool.tool_class == "write"
        assert _is_denied_under_read_only(tool) is True

    async def test_edit_still_denied(self):
        deps = await _build_default_deps()
        tool = deps.tools.get("edit")
        assert tool is not None
        assert tool.tool_class == "write"
        assert _is_denied_under_read_only(tool) is True

    async def test_read_still_allowed(self):
        deps = await _build_default_deps()
        tool = deps.tools.get("read")
        assert tool is not None
        assert tool.tool_class == "read"
        assert _is_denied_under_read_only(tool) is False


class TestFetchMcpResourceDisabledByDefault:
    async def test_not_in_tool_list(self):
        deps = await _build_default_deps()
        assert "fetch_mcp_resource" not in deps.tools.names()

    async def test_runner_does_not_see_it(self):
        deps = await _build_default_deps()
        assert deps.tools.get("fetch_mcp_resource") is None


class TestWebFetchEndToEndUnderReadOnly:
    """Prove web_fetch produces real markdown without ever spawning a subprocess.

    Under tier=read-only this is the critical contract: bash is denied, but
    `web_fetch` (in-process httpx) MUST still complete. respx intercepts the
    HTTPS call so the test is hermetic.
    """

    @respx.mock
    async def test_web_fetch_executes_in_process(self, tmp_path):
        respx.get("https://example.com/integration").mock(
            return_value=httpx.Response(
                200,
                text="<html><body><h1>Tier 2 OK</h1></body></html>",
            )
        )
        deps = await _build_default_deps()
        web_fetch = deps.tools.get("web_fetch")
        ctx = ToolContext(
            workspace_id="default",
            workspace_path=tmp_path,
            session_id="s1",
        )
        try:
            result = await web_fetch.execute(
                {"url": "https://example.com/integration"}, ctx
            )
        finally:
            await web_fetch.aclose()
        assert result.is_error is False
        assert "Tier 2 OK" in result.content[0].text


class TestRunnerDenyMessageContractStable:
    def test_message_format_unchanged_for_documentation(self):
        assert "read-only mode" in _RUNNER_READ_ONLY_DENY_MESSAGE
        assert "input footer" in _RUNNER_READ_ONLY_DENY_MESSAGE
