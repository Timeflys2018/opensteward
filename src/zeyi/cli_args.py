"""CLI argument parsing for the zeyi command.

Separated from app.py to keep CLI parsing testable without pulling in
FastAPI/uvicorn/litellm import chains.
"""
from __future__ import annotations

import argparse


def parse_cli_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI args for the zeyi command.

    Returns a namespace with: cmd (str|None), port (int|None), host (str|None).
    `zeyi` (no args) → cmd=None, port=None, host=None → starts webui with defaults.
    `zeyi webui` → cmd="webui" → same behavior, explicit alias.
    `zeyi --port X` → port=X, cmd=None → starts webui on port X.
    """
    parser = argparse.ArgumentParser(prog="zeyi", description="Zeyi AI Agent — start web UI")
    parser.add_argument("-V", "--version", action="store_true", help="Show version and exit")
    sub = parser.add_subparsers(dest="cmd")

    p_webui = sub.add_parser("webui", help="Start web server + UI (default behavior)")
    p_webui.add_argument("-p", "--port", type=int, default=None)
    p_webui.add_argument("--host", default=None)

    parser.add_argument("-p", "--port", type=int, default=None)
    parser.add_argument("--host", default=None)

    args = parser.parse_args(argv)
    if getattr(args, "version", False):
        from importlib.metadata import version

        print(f"zeyi {version('zeyi')}")
        raise SystemExit(0)
    return args
