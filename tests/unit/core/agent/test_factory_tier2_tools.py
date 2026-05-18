from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from pyclaw.core.agent.factory import create_agent_runner_deps
from pyclaw.infra.settings import Settings
from pyclaw.storage.session.base import InMemorySessionStore


def _names(deps) -> set[str]:
    return set(deps.tools.names())


async def test_default_settings_register_web_fetch_grep_glob():
    deps = await create_agent_runner_deps(Settings(), InMemorySessionStore())
    names = _names(deps)
    assert "web_fetch" in names
    assert "grep" in names
    assert "glob" in names


async def test_default_settings_omit_fetch_mcp_resource():
    deps = await create_agent_runner_deps(Settings(), InMemorySessionStore())
    assert "fetch_mcp_resource" not in _names(deps)


async def test_disabling_web_fetch_omits_it():
    settings = Settings.model_validate(
        {"builtinTools": {"webFetchEnabled": False}}
    )
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())
    names = _names(deps)
    assert "web_fetch" not in names
    assert "grep" in names
    assert "glob" in names


async def test_disabling_grep_omits_it():
    settings = Settings.model_validate({"builtinTools": {"grepEnabled": False}})
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())
    names = _names(deps)
    assert "grep" not in names
    assert "web_fetch" in names
    assert "glob" in names


async def test_disabling_glob_omits_it():
    settings = Settings.model_validate({"builtinTools": {"globEnabled": False}})
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())
    assert "glob" not in _names(deps)


async def test_fetch_mcp_resource_enabled_with_manager_registers():
    settings = Settings.model_validate(
        {"builtinTools": {"fetchMcpResourceEnabled": True}}
    )
    fake_manager = MagicMock()
    deps = await create_agent_runner_deps(
        settings, InMemorySessionStore(), mcp_manager=fake_manager
    )
    assert "fetch_mcp_resource" in _names(deps)


async def test_fetch_mcp_resource_enabled_without_manager_skipped():
    settings = Settings.model_validate(
        {"builtinTools": {"fetchMcpResourceEnabled": True}}
    )
    deps = await create_agent_runner_deps(
        settings, InMemorySessionStore(), mcp_manager=None
    )
    assert "fetch_mcp_resource" not in _names(deps)


async def test_all_tier2_tools_disabled():
    settings = Settings.model_validate(
        {
            "builtinTools": {
                "webFetchEnabled": False,
                "grepEnabled": False,
                "globEnabled": False,
                "fetchMcpResourceEnabled": False,
            }
        }
    )
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())
    names = _names(deps)
    assert "web_fetch" not in names
    assert "grep" not in names
    assert "glob" not in names
    assert "fetch_mcp_resource" not in names
    assert "bash" in names
    assert "read" in names


async def test_web_fetch_settings_threaded_through():
    settings = Settings.model_validate(
        {
            "webFetch": {
                "timeoutSeconds": 5.0,
                "allowedSchemes": ["https", "http"],
            }
        }
    )
    deps = await create_agent_runner_deps(settings, InMemorySessionStore())
    web_fetch = deps.tools.get("web_fetch")
    assert web_fetch is not None
    assert web_fetch._settings.timeout_seconds == 5.0
    assert web_fetch._settings.allowed_schemes == ["https", "http"]
