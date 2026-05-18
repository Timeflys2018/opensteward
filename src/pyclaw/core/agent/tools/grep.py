from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Any

from pyclaw.core.agent.tools.registry import ToolContext, error_result, text_result
from pyclaw.core.agent.tools.workspace import WorkspaceBoundaryError, WorkspaceResolver
from pyclaw.models import ToolResult

logger = logging.getLogger(__name__)

_BINARY_SNIFF_BYTES = 8192
_DEFAULT_RUN_TIMEOUT_SECONDS = 5.0
_TRUNCATION_MARKER = "[truncated: max_results reached]"


def _is_probably_binary(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            chunk = fh.read(_BINARY_SNIFF_BYTES)
    except OSError:
        return True
    return b"\x00" in chunk


class GrepTool:
    name = "grep"
    description = (
        "Search files in the workspace for lines matching a regular expression. "
        "Returns structured matches as JSON: a list of {path, line_number, line}. "
        "Uses Python's `re` module (no PCRE-only features such as lookbehind, "
        "recursion, or possessive quantifiers). Honors the workspace boundary, "
        "skips binary files (null byte sniff), and bounds runtime to 5 seconds."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Python re-compatible regular expression",
            },
            "path": {
                "type": "string",
                "description": (
                    "Workspace-relative directory to scan. Defaults to '.'."
                ),
            },
            "include": {
                "type": "string",
                "description": (
                    "Glob pattern restricting which files are scanned (passed "
                    "to pathlib.Path.rglob). Defaults to '**/*'."
                ),
            },
            "max_results": {
                "type": "integer",
                "description": "Cap on returned matches. Defaults to 200.",
            },
            "case_sensitive": {
                "type": "boolean",
                "description": "Case-sensitive matching. Defaults to true.",
            },
        },
        "required": ["pattern"],
    }
    side_effect = False
    tool_class = "read"

    def __init__(
        self,
        resolver: WorkspaceResolver,
        run_timeout_seconds: float = _DEFAULT_RUN_TIMEOUT_SECONDS,
    ) -> None:
        self._resolver = resolver
        self._timeout = run_timeout_seconds

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.get("_call_id", "")
        pattern = args.get("pattern")
        if not isinstance(pattern, str) or not pattern:
            return error_result(call_id, "grep: 'pattern' is required")
        if context.abort.is_set():
            return error_result(call_id, "grep: aborted")

        path_arg = args.get("path", ".")
        if not isinstance(path_arg, str) or not path_arg:
            path_arg = "."
        include = args.get("include", "**/*")
        if not isinstance(include, str) or not include:
            include = "**/*"
        max_results = args.get("max_results", 200)
        if not isinstance(max_results, int) or max_results <= 0:
            max_results = 200
        case_sensitive = args.get("case_sensitive", True)
        if not isinstance(case_sensitive, bool):
            case_sensitive = True

        flags = re.MULTILINE | (0 if case_sensitive else re.IGNORECASE)
        try:
            compiled = re.compile(pattern, flags)
        except re.error as exc:
            return error_result(call_id, f"grep: invalid regex: {exc}")

        try:
            search_root = self._resolver.resolve_within(
                context.workspace_path, path_arg
            )
        except WorkspaceBoundaryError as exc:
            return error_result(call_id, f"grep: {exc}")

        if not search_root.exists():
            return error_result(call_id, f"grep: path not found: {path_arg}")

        workspace_abs = context.workspace_path.resolve()

        try:
            matches, truncated = await asyncio.wait_for(
                asyncio.to_thread(
                    _run_grep,
                    search_root,
                    workspace_abs,
                    include,
                    compiled,
                    max_results,
                    context.abort,
                ),
                timeout=self._timeout,
            )
        except asyncio.TimeoutError:
            return error_result(
                call_id,
                f"grep: run exceeded {self._timeout}s timeout",
            )

        if context.abort.is_set():
            return error_result(call_id, "grep: aborted during scan")

        payload: dict[str, Any] = {"matches": matches, "count": len(matches)}
        if truncated:
            payload["truncated"] = True
            payload["truncated_reason"] = _TRUNCATION_MARKER
        return text_result(call_id, json.dumps(payload, ensure_ascii=False))


def _run_grep(
    search_root: Path,
    workspace_abs: Path,
    include: str,
    compiled: re.Pattern[str],
    max_results: int,
    abort: asyncio.Event,
) -> tuple[list[dict[str, Any]], bool]:
    matches: list[dict[str, Any]] = []
    truncated = False
    for candidate in search_root.rglob(include):
        if abort.is_set():
            break
        if not candidate.is_file():
            continue
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        try:
            resolved.relative_to(workspace_abs)
        except ValueError:
            continue
        if _is_probably_binary(resolved):
            continue
        try:
            with resolved.open("r", encoding="utf-8", errors="replace") as fh:
                for line_number, line in enumerate(fh, start=1):
                    if compiled.search(line):
                        matches.append(
                            {
                                "path": str(resolved.relative_to(workspace_abs)),
                                "line_number": line_number,
                                "line": line.rstrip("\n"),
                            }
                        )
                        if len(matches) >= max_results:
                            truncated = True
                            return matches, truncated
        except OSError:
            continue
    return matches, truncated
