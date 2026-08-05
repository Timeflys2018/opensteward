from __future__ import annotations

from unione.core.commands.builtin import register_builtin_commands
from unione.core.commands.registry import CommandRegistry
from unione.core.commands.spec import ALL_CHANNELS
from unione.core.commands.steering import cmd_btw, cmd_steer


def test_steer_registered_with_steering_category():
    registry = CommandRegistry()
    register_builtin_commands(registry)

    spec = registry.get("/steer")
    assert spec is not None
    assert spec.category == "steering"
    assert spec.requires_idle is False
    assert spec.channels == ALL_CHANNELS
    assert spec.handler is cmd_steer
    assert spec.help_text
    assert spec.args_hint == "<message>"


def test_btw_registered_with_steering_category():
    registry = CommandRegistry()
    register_builtin_commands(registry)

    spec = registry.get("/btw")
    assert spec is not None
    assert spec.category == "steering"
    assert spec.requires_idle is False
    assert spec.channels == ALL_CHANNELS
    assert spec.handler is cmd_btw
    assert spec.help_text
    assert spec.args_hint == "<question>"


def test_total_registered_count_grows_by_2_with_new_commands():
    """Original 21 + steering (/steer /btw) + tier (/tier) + Sprint 2 /mcp + Sprint 3 /admin + Sprint 5 /agents = 27 specs."""
    registry = CommandRegistry()
    register_builtin_commands(registry)

    assert len(registry._specs) == 27  # noqa: SLF001
    assert "/steer" in registry._specs  # noqa: SLF001
    assert "/btw" in registry._specs  # noqa: SLF001
    assert "/tier" in registry._specs  # noqa: SLF001
    assert "/mcp" in registry._specs  # noqa: SLF001
    assert "/admin" in registry._specs  # noqa: SLF001
    assert "/agents" in registry._specs  # noqa: SLF001
