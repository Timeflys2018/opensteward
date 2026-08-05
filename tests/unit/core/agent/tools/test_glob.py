from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from unione.core.agent.tools.glob import GlobTool
from unione.core.agent.tools.registry import ToolContext
from unione.core.agent.tools.workspace import WorkspaceResolver
from unione.models import WorkspaceConfig


def _resolver(_tmp_path: Path) -> WorkspaceResolver:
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


async def test_glob_recursive_python_files(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("a")
    (tmp_path / "src" / "lib").mkdir()
    (tmp_path / "src" / "lib" / "b.py").write_text("b")
    (tmp_path / "README.md").write_text("md")
    tool = GlobTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "**/*.py"}, _ctx(tmp_path)))
    paths = set(payload["paths"])
    assert "src/a.py" in paths
    assert "src/lib/b.py" in paths
    assert "README.md" not in paths


async def test_glob_mtime_descending_order(tmp_path):
    older = tmp_path / "older.py"
    newer = tmp_path / "newer.py"
    older.write_text("o")
    newer.write_text("n")
    epoch = 1_700_000_000.0
    os.utime(older, (epoch, epoch))
    os.utime(newer, (epoch + 1000, epoch + 1000))
    tool = GlobTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "*.py"}, _ctx(tmp_path)))
    assert payload["paths"][0] == "newer.py"
    assert payload["paths"][1] == "older.py"


async def test_glob_max_results_truncates(tmp_path):
    for i in range(20):
        (tmp_path / f"file_{i}.py").write_text(str(i))
    tool = GlobTool(_resolver(tmp_path))
    payload = _payload(
        await tool.execute({"pattern": "*.py", "max_results": 5}, _ctx(tmp_path))
    )
    assert payload["count"] == 5
    assert payload["truncated"] is True


async def test_glob_path_outside_workspace_rejected(tmp_path):
    tool = GlobTool(_resolver(tmp_path))
    msg = _err(
        await tool.execute({"pattern": "*", "path": "/etc"}, _ctx(tmp_path))
    )
    assert "escapes workspace" in msg or "glob:" in msg


async def test_glob_path_not_found_returns_error(tmp_path):
    tool = GlobTool(_resolver(tmp_path))
    msg = _err(
        await tool.execute(
            {"pattern": "*", "path": "nonexistent"}, _ctx(tmp_path)
        )
    )
    assert "not found" in msg


async def test_glob_missing_pattern_rejected(tmp_path):
    tool = GlobTool(_resolver(tmp_path))
    assert _err(await tool.execute({}, _ctx(tmp_path)))


async def test_glob_aborts_when_event_set(tmp_path):
    (tmp_path / "x.py").write_text("x")
    tool = GlobTool(_resolver(tmp_path))
    ctx = _ctx(tmp_path)
    ctx.abort.set()
    msg = _err(await tool.execute({"pattern": "*.py"}, ctx))
    assert "aborted" in msg


async def test_glob_excludes_symlink_pointing_outside(tmp_path):
    inside = tmp_path / "real.py"
    inside.write_text("inside")
    outside_dir = tmp_path.parent / "outside_workspace_dir"
    outside_dir.mkdir(exist_ok=True)
    outside_target = outside_dir / "external.py"
    outside_target.write_text("outside")
    link = tmp_path / "link.py"
    try:
        link.symlink_to(outside_target)
    except OSError:
        pytest.skip("symlinks not supported on this filesystem")
    try:
        tool = GlobTool(_resolver(tmp_path))
        payload = _payload(await tool.execute({"pattern": "*.py"}, _ctx(tmp_path)))
        paths = set(payload["paths"])
        assert "real.py" in paths
        assert "link.py" not in paths
    finally:
        outside_target.unlink(missing_ok=True)
        outside_dir.rmdir()


async def test_glob_returns_directories_excluded(tmp_path):
    (tmp_path / "subdir").mkdir()
    (tmp_path / "subdir" / "file.py").write_text("x")
    tool = GlobTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "*"}, _ctx(tmp_path)))
    assert "subdir" not in payload["paths"]


async def test_glob_tool_class_is_read(tmp_path):
    assert GlobTool(_resolver(tmp_path)).tool_class == "read"


async def test_glob_no_side_effect(tmp_path):
    assert GlobTool(_resolver(tmp_path)).side_effect is False


async def test_glob_default_pattern_works(tmp_path):
    (tmp_path / "x.py").write_text("x")
    tool = GlobTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "**/*"}, _ctx(tmp_path)))
    assert "x.py" in payload["paths"]


async def test_glob_empty_workspace(tmp_path):
    tool = GlobTool(_resolver(tmp_path))
    payload = _payload(await tool.execute({"pattern": "*.py"}, _ctx(tmp_path)))
    assert payload["count"] == 0
    assert payload["paths"] == []
