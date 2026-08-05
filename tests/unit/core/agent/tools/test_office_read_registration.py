"""Tests for ``register_tier2_builtin_tools`` office_read registration.

Verifies: (a) office_read registered when enabled+installed,
(b) NOT registered when disabled, (c) graceful skip when enabled
but markitdown not installed (ImportError handled).
"""
from __future__ import annotations

from unittest.mock import patch

from pyclaw.core.agent.tools.builtin import register_tier2_builtin_tools
from pyclaw.core.agent.tools.registry import ToolRegistry
from pyclaw.core.agent.tools.workspace import WorkspaceResolver
from pyclaw.infra.settings import (
    BuiltinToolSettings,
    OfficeReadSettings,
    WebFetchSettings,
)
from pyclaw.models import WorkspaceConfig


def _resolver() -> WorkspaceResolver:
    return WorkspaceResolver(WorkspaceConfig())


def _settings_disabled() -> BuiltinToolSettings:
    return BuiltinToolSettings(
        web_fetch_enabled=False,
        grep_enabled=False,
        glob_enabled=False,
        fetch_mcp_resource_enabled=False,
        office_read_enabled=False,
    )


def _settings_office_enabled() -> BuiltinToolSettings:
    return BuiltinToolSettings(
        web_fetch_enabled=False,
        grep_enabled=False,
        glob_enabled=False,
        fetch_mcp_resource_enabled=False,
        office_read_enabled=True,
    )


def test_office_read_not_registered_when_disabled():
    registry = ToolRegistry()
    register_tier2_builtin_tools(
        registry,
        _resolver(),
        _settings_disabled(),
        WebFetchSettings(),
        office_read_settings=OfficeReadSettings(),
    )
    tool_names = registry.names()
    assert "office_read" not in tool_names


def test_office_read_registered_when_enabled_and_installed():
    registry = ToolRegistry()
    register_tier2_builtin_tools(
        registry,
        _resolver(),
        _settings_office_enabled(),
        WebFetchSettings(),
        office_read_settings=OfficeReadSettings(),
    )
    tool_names = registry.names()
    assert "office_read" in tool_names


def test_office_read_skipped_when_enabled_but_not_installed():
    registry = ToolRegistry()
    with patch(
        "pyclaw.core.agent.tools.office_read.OfficeReadTool",
        side_effect=ImportError("simulated: markitdown not installed"),
    ):
        register_tier2_builtin_tools(
            registry,
            _resolver(),
            _settings_office_enabled(),
            WebFetchSettings(),
            office_read_settings=OfficeReadSettings(),
        )
    tool_names = registry.names()
    assert "office_read" not in tool_names
