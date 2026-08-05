from __future__ import annotations

import json
from pathlib import Path

import pytest

from unione.core.agent.tools.grep import GrepTool
from unione.core.agent.tools.registry import ToolContext
from unione.core.agent.tools.workspace import WorkspaceResolver
from unione.models import WorkspaceConfig


def _resolver(tmp_path: Path) -> WorkspaceResolver:
    return WorkspaceResolver(WorkspaceConfig())


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(
        workspace_id="default",
        workspace_path=tmp_path,
        session_id="s1",
    )


def _payload(result):
    assert result.is_error is False
    return json.loads(result.content[0].text)


def _err(result):
    assert result.is_error is True
    return result.content[0].text


async def test_grep_finds_match(tmp_path):
    (tmp_path / "app.py").write_text("def main():\n    return 0\n")
    tool = GrepTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "def main"}, _ctx(tmp_path)))
    assert payload["count"] == 1
    match = payload["matches"][0]
    assert match["path"] == "app.py"
    assert match["line_number"] == 1
    assert "def main" in match["line"]


async def test_grep_case_insensitive(tmp_path):
    (tmp_path / "a.py").write_text("HELLO world\n")
    tool = GrepTool(_resolver(tmp_path))
    payload = _payload(
        await tool.execute(
            {"pattern": "hello", "case_sensitive": False}, _ctx(tmp_path)
        )
    )
    assert payload["count"] == 1


async def test_grep_default_case_sensitive(tmp_path):
    (tmp_path / "a.py").write_text("HELLO world\n")
    tool = GrepTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "hello"}, _ctx(tmp_path)))
    assert payload["count"] == 0


async def test_grep_include_filters_by_glob(tmp_path):
    (tmp_path / "a.py").write_text("target line\n")
    (tmp_path / "b.md").write_text("target line\n")
    tool = GrepTool(_resolver(tmp_path))
    payload = _payload(
        await tool.execute(
            {"pattern": "target", "include": "*.py"}, _ctx(tmp_path)
        )
    )
    assert payload["count"] == 1
    assert payload["matches"][0]["path"] == "a.py"


async def test_grep_recursive_default(tmp_path):
    nested = tmp_path / "src" / "lib"
    nested.mkdir(parents=True)
    (nested / "deep.py").write_text("found\n")
    (tmp_path / "shallow.py").write_text("found\n")
    tool = GrepTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "found"}, _ctx(tmp_path)))
    assert payload["count"] == 2
    paths = {m["path"] for m in payload["matches"]}
    assert "shallow.py" in paths
    assert "src/lib/deep.py" in paths


async def test_grep_max_results_truncates(tmp_path):
    body = "\n".join(f"hit-{i}" for i in range(50)) + "\n"
    (tmp_path / "log.txt").write_text(body)
    tool = GrepTool(_resolver(tmp_path))
    payload = _payload(
        await tool.execute({"pattern": "hit", "max_results": 10}, _ctx(tmp_path))
    )
    assert payload["count"] == 10
    assert payload["truncated"] is True


async def test_grep_invalid_regex_returns_error(tmp_path):
    tool = GrepTool(_resolver(tmp_path))
    msg = _err(await tool.execute({"pattern": "[invalid"}, _ctx(tmp_path)))
    assert "invalid regex" in msg


async def test_grep_path_outside_workspace_rejected(tmp_path):
    tool = GrepTool(_resolver(tmp_path))
    msg = _err(await tool.execute({"pattern": "x", "path": "/etc"}, _ctx(tmp_path)))
    assert "escapes workspace" in msg or "grep:" in msg


async def test_grep_skips_binary_files(tmp_path):
    (tmp_path / "binary.bin").write_bytes(b"hello\x00world\nmore\n")
    (tmp_path / "text.txt").write_text("hello world\n")
    tool = GrepTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "hello"}, _ctx(tmp_path)))
    paths = {m["path"] for m in payload["matches"]}
    assert "text.txt" in paths
    assert "binary.bin" not in paths


async def test_grep_missing_pattern_rejected(tmp_path):
    tool = GrepTool(_resolver(tmp_path))
    assert _err(await tool.execute({}, _ctx(tmp_path)))


async def test_grep_path_not_found_returns_error(tmp_path):
    tool = GrepTool(_resolver(tmp_path))
    msg = _err(
        await tool.execute({"pattern": "x", "path": "nonexistent"}, _ctx(tmp_path))
    )
    assert "not found" in msg


async def test_grep_aborts_when_event_set(tmp_path):
    (tmp_path / "a.py").write_text("x\n")
    tool = GrepTool(_resolver(tmp_path))
    ctx = _ctx(tmp_path)
    ctx.abort.set()
    msg = _err(await tool.execute({"pattern": "x"}, ctx))
    assert "aborted" in msg


async def test_grep_runtime_timeout(tmp_path):
    body = "matchy\n" * 100
    (tmp_path / "a.py").write_text(body)
    tool = GrepTool(_resolver(tmp_path), run_timeout_seconds=0.000001)
    msg = _err(await tool.execute({"pattern": "matchy"}, _ctx(tmp_path)))
    assert "timeout" in msg.lower()


async def test_grep_tool_class_is_read(tmp_path):
    assert GrepTool(_resolver(tmp_path)).tool_class == "read"


async def test_grep_no_side_effect(tmp_path):
    assert GrepTool(_resolver(tmp_path)).side_effect is False


async def test_grep_returns_line_numbers_1_indexed(tmp_path):
    (tmp_path / "a.py").write_text("line1\nline2\ntarget\nline4\n")
    tool = GrepTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "target"}, _ctx(tmp_path)))
    assert payload["count"] == 1
    assert payload["matches"][0]["line_number"] == 3
