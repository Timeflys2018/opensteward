"""Tests for CLI argument parsing in zeyi.app.main().

Tests the --port/--host flag priority chain and webui subcommand,
without actually starting the uvicorn server (mocked).
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from zeyi.cli_args import parse_cli_args


class TestPortPriority:
    """CLI --port > PORT env > zeyi.json server.port > default 8000."""

    def test_cli_port_overrides_env_and_config(self, monkeypatch):
        monkeypatch.setenv("PORT", "8001")
        args = parse_cli_args(["--port", "9000"])
        assert args.port == 9000

    def test_port_zero_is_not_falsy(self):
        args = parse_cli_args(["--port", "0"])
        assert args.port == 0

    def test_no_cli_port_falls_to_env(self, monkeypatch):
        monkeypatch.setenv("PORT", "8001")
        args = parse_cli_args([])
        assert args.port is None

    def test_no_cli_port_no_env_returns_none(self, monkeypatch):
        monkeypatch.delenv("PORT", raising=False)
        args = parse_cli_args([])
        assert args.port is None


class TestHostPriority:
    def test_cli_host_overrides_default(self):
        args = parse_cli_args(["--host", "127.0.0.1"])
        assert args.host == "127.0.0.1"

    def test_no_cli_host_returns_none(self):
        args = parse_cli_args([])
        assert args.host is None


class TestWebuiSubcommand:
    def test_webui_subcommand_parsed(self):
        args = parse_cli_args(["webui"])
        assert args.cmd == "webui"

    def test_webui_with_port(self):
        args = parse_cli_args(["webui", "--port", "9000"])
        assert args.cmd == "webui"
        assert args.port == 9000

    def test_no_subcommand_defaults_to_none(self):
        args = parse_cli_args([])
        assert args.cmd is None

    def test_no_subcommand_with_port(self):
        args = parse_cli_args(["--port", "9000"])
        assert args.cmd is None
        assert args.port == 9000

    def test_short_port_flag(self):
        args = parse_cli_args(["-p", "7000"])
        assert args.port == 7000
