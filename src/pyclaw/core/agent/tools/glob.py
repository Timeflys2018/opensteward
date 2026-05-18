from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from pyclaw.core.agent.tools.registry import ToolContext, error_result, text_result
from pyclaw.core.agent.tools.workspace import WorkspaceBoundaryError, WorkspaceResolver
from pyclaw.models import ToolResult

logger = logging.getLogger(__name__)


class GlobTool:
    name = "glob"
    description = (
        "List workspace files matching a glob pattern, sorted by mtime "
        "descending (newest first). Honors the workspace boundary; "
        "silently excludes symlinks whose resolved target falls outside "
        "the workspace."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Glob pattern (e.g., '**/*.py')",
            },
            "path": {
                "type": "string",
                "description": (
                    "Workspace-relative directory to scan. Defaults to '.'."
                ),
            },
            "max_results": {
                "type": "integer",
                "description": "Cap on returned paths. Defaults to 500.",
            },
        },
        "required": ["pattern"],
    }
    side_effect = False
    tool_class = "read"

    def __init__(self, resolver: WorkspaceResolver) -> None:
        self._resolver = resolver

    async def execute(self, args: dict[str, Any], context: ToolContext) -> ToolResult:
        call_id = args.get("_call_id", "")
        pattern = args.get("pattern")
        if not isinstance(pattern, str) or not pattern:
            return error_result(call_id, "glob: 'pattern' is required")
        if context.abort.is_set():
            return error_result(call_id, "glob: aborted")

        path_arg = args.get("path", ".")
        if not isinstance(path_arg, str) or not path_arg:
            path_arg = "."
        max_results = args.get("max_results", 500)
        if not isinstance(max_results, int) or max_results <= 0:
            max_results = 500

        try:
            search_root = self._resolver.resolve_within(
                context.workspace_path, path_arg
            )
        except WorkspaceBoundaryError as exc:
            return error_result(call_id, f"glob: {exc}")

        if not search_root.exists():
            return error_result(call_id, f"glob: path not found: {path_arg}")

        workspace_abs = context.workspace_path.resolve()
        paths, truncated = await asyncio.to_thread(
            _run_glob,
            search_root,
            workspace_abs,
            pattern,
            max_results,
            context.abort,
        )

        if context.abort.is_set():
            return error_result(call_id, "glob: aborted during scan")

        payload: dict[str, Any] = {"paths": paths, "count": len(paths)}
        if truncated:
            payload["truncated"] = True
            payload["truncated_reason"] = "max_results reached"
        return text_result(call_id, json.dumps(payload, ensure_ascii=False))


def _run_glob(
    search_root: Path,
    workspace_abs: Path,
    pattern: str,
    max_results: int,
    abort: asyncio.Event,
) -> tuple[list[str], bool]:
    candidates: list[tuple[float, str]] = []
    for candidate in search_root.rglob(pattern):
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
            logger.debug("glob: skipping out-of-workspace symlink target %s", resolved)
            continue
        try:
            mtime = resolved.stat().st_mtime
        except OSError:
            continue
        candidates.append((mtime, str(resolved.relative_to(workspace_abs))))

    candidates.sort(key=lambda item: item[0], reverse=True)
    truncated = len(candidates) > max_results
    if truncated:
        candidates = candidates[:max_results]
    return [path for _mtime, path in candidates], truncated
