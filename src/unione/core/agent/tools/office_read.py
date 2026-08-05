"""``office_read`` builtin tool — converts Office documents to Markdown.

Follows the Tier 2 builtin tool pattern (``web_fetch``/``grep``/``glob``):
in-process (no subprocess, no srt sandbox), ``tool_class="read"``,
``side_effect=False``, workspace-boundary enforced by ``WorkspaceResolver``.

Uses Microsoft MarkItDown to convert ``.docx``/``.xlsx``/``.pptx`` files to
Markdown text. Requires the ``[office]`` extras (``pip install unione[office]``).

Design decisions (see ``openspec/changes/add-office-read-builtin-tool/design.md``):
- D1: MarkItDown as conversion library (171K stars, 13.2M monthly downloads)
- D2: In-process, ``tool_class="read"``, sandbox bypass (same as web_fetch)
- D3: Flag + settings class (mirrors WebFetchSettings)
- D4: Lazy import of MarkItDown (cold import ~3.35s, avoid slowing startup)
- D5: Truncation strategy (``\\n\\n…[truncated]…`` marker, same as web_fetch)
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from unione.core.agent.tools.registry import ToolContext, error_result, text_result
from unione.core.agent.tools.workspace import WorkspaceBoundaryError, WorkspaceResolver
from unione.infra.settings import OfficeReadSettings
from unione.models import ToolResult

logger = logging.getLogger(__name__)

_TRUNCATION_MARKER = "\n\n…[truncated]…"


class OfficeReadTool:
    name = "office_read"
    description = (
        "Read an Office document (.docx, .xlsx, .pptx) within the workspace and "
        "return its content as Markdown. In-process, no subprocess. Suitable "
        "for read-only sessions. Note: table structure may be imprecise, "
        "embedded images are not extracted. For exact cell data or "
        "format-preserving operations, use bash with openpyxl/python-docx/"
        "python-pptx directly. Returns truncated Markdown when content "
        "exceeds the configured max_chars."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to the Office file (relative to workspace)",
            },
            "max_chars": {
                "type": "integer",
                "description": (
                    "Maximum characters to return after Markdown conversion. "
                    "Defaults to and is capped by OfficeReadSettings.max_chars."
                ),
            },
        },
        "required": ["path"],
    }
    side_effect = False
    tool_class = "read"

    def __init__(
        self,
        settings: OfficeReadSettings,
        resolver: WorkspaceResolver,
    ) -> None:
        self._settings = settings
        self._resolver = resolver
        # Lazy import MarkItDown — cold import ~3.35s, only pay when tool is used
        self._markitdown: Any = None
        self._md_instance: Any = None

    def _get_markitdown(self) -> Any:
        """Lazily import and cache MarkItDown converter."""
        if self._md_instance is None:
            try:
                from markitdown import MarkItDown

                self._md_instance = MarkItDown()
            except ImportError as exc:
                raise ImportError(
                    "markitdown is not installed. Install with: "
                    "pip install 'unione[office]'"
                ) from exc
        return self._md_instance

    async def execute(
        self, args: dict[str, Any], context: ToolContext
    ) -> ToolResult:
        call_id = args.get("_call_id", "")
        raw_path = args.get("path")
        if not isinstance(raw_path, str) or not raw_path:
            return error_result(call_id, "office_read: 'path' is required")

        if context.abort.is_set():
            return error_result(call_id, "office_read: aborted")

        # Check extension before workspace resolution (fail fast)
        ext = Path(raw_path).suffix.lower()
        allowed = [e.lower() for e in self._settings.allowed_extensions]
        if ext not in allowed:
            return error_result(
                call_id,
                f"office_read: unsupported extension {ext!r}, "
                f"allowed: {allowed!r}",
            )

        # Resolve path within workspace boundary
        try:
            full_path = self._resolver.resolve_within(context.workspace_path, raw_path)
        except WorkspaceBoundaryError as exc:
            return error_result(call_id, str(exc))

        if not full_path.exists():
            return error_result(call_id, f"office_read: file not found: {raw_path}")
        if full_path.is_dir():
            return error_result(call_id, f"office_read: {raw_path} is a directory")

        # Determine effective max_chars
        cap = self._settings.max_chars
        requested = args.get("max_chars")
        if isinstance(requested, int) and requested > 0:
            cap = min(cap, requested)

        # Convert using MarkItDown
        try:
            md_converter = self._get_markitdown()
            result_obj = md_converter.convert(str(full_path))
            # MarkItDown returns a result object with .text_content attribute
            md_text = (
                result_obj.text_content
                if hasattr(result_obj, "text_content")
                else str(result_obj)
            )
        except ImportError:
            return error_result(
                call_id,
                "office_read: markitdown is not installed. "
                "Install with: pip install 'unione[office]'",
            )
        except Exception as exc:
            logger.warning("office_read: conversion failed for %s: %s", raw_path, exc)
            return error_result(
                call_id,
                f"office_read: conversion failed: {exc}",
            )

        if not isinstance(md_text, str):
            md_text = str(md_text)
        md_text = md_text.strip()

        # Truncate if needed
        truncated = False
        if len(md_text) > cap:
            md_text = md_text[:cap]
            truncated = True

        if truncated:
            md_text = md_text + _TRUNCATION_MARKER

        return text_result(call_id, md_text)
