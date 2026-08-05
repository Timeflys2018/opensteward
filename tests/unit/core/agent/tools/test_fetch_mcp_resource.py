from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from unione.core.agent.tools.fetch_mcp_resource import FetchMcpResourceTool
from unione.core.agent.tools.registry import ToolContext


@dataclass
class _FakeStatus:
    name: str
    status: str = "connected"


@dataclass
class _ResourceText:
    text: str


@dataclass
class _ResourceBlob:
    blob: bytes
    mimeType: str


@dataclass
class _Response:
    contents: list[Any]


class _FakeSession:
    def __init__(self, response: _Response | None = None, raise_exc: Exception | None = None) -> None:
        self._response = response
        self._raise = raise_exc
        self.calls: list[str] = []

    async def read_resource(self, uri: str):
        self.calls.append(uri)
        if self._raise is not None:
            raise self._raise
        return self._response


class _FakeManager:
    def __init__(
        self,
        servers: list[_FakeStatus],
        sessions: dict[str, _FakeSession],
    ) -> None:
        self._servers = servers
        self._sessions = sessions

    def list_servers(self):
        return self._servers

    def get_session(self, name: str):
        return self._sessions.get(name)


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(
        workspace_id="default",
        workspace_path=tmp_path,
        session_id="s1",
    )


def _err(result):
    assert result.is_error is True
    return result.content[0].text


def _text(result):
    assert result.is_error is False
    return result.content[0].text


async def test_fetch_mcp_resource_reads_text(tmp_path):
    session = _FakeSession(
        response=_Response(contents=[_ResourceText(text="# README\n\nHello")])
    )
    manager = _FakeManager(
        servers=[_FakeStatus("filesystem")],
        sessions={"filesystem": session},
    )
    tool = FetchMcpResourceTool(manager)
    text = _text(
        await tool.execute(
            {"server": "filesystem", "uri": "file:///workspace/README.md"},
            _ctx(tmp_path),
        )
    )
    assert "README" in text
    assert "Hello" in text
    assert session.calls == ["file:///workspace/README.md"]


async def test_fetch_mcp_resource_unknown_server(tmp_path):
    manager = _FakeManager(servers=[_FakeStatus("filesystem")], sessions={})
    tool = FetchMcpResourceTool(manager)
    msg = _err(
        await tool.execute(
            {"server": "nonexistent", "uri": "x://y"}, _ctx(tmp_path)
        )
    )
    assert "not configured" in msg
    assert "filesystem" in msg


async def test_fetch_mcp_resource_disconnected_server(tmp_path):
    manager = _FakeManager(
        servers=[_FakeStatus("filesystem", status="failed")],
        sessions={},
    )
    tool = FetchMcpResourceTool(manager)
    msg = _err(
        await tool.execute(
            {"server": "filesystem", "uri": "x://y"}, _ctx(tmp_path)
        )
    )
    assert "not connected" in msg


async def test_fetch_mcp_resource_session_error(tmp_path):
    session = _FakeSession(raise_exc=RuntimeError("boom"))
    manager = _FakeManager(
        servers=[_FakeStatus("filesystem")],
        sessions={"filesystem": session},
    )
    tool = FetchMcpResourceTool(manager)
    msg = _err(
        await tool.execute(
            {"server": "filesystem", "uri": "x://y"}, _ctx(tmp_path)
        )
    )
    assert "RuntimeError" in msg
    assert "boom" in msg


async def test_fetch_mcp_resource_blob_returns_descriptor(tmp_path):
    session = _FakeSession(
        response=_Response(
            contents=[_ResourceBlob(blob=b"\x00\x01\x02", mimeType="image/png")]
        )
    )
    manager = _FakeManager(
        servers=[_FakeStatus("filesystem")],
        sessions={"filesystem": session},
    )
    tool = FetchMcpResourceTool(manager)
    text = _text(
        await tool.execute(
            {"server": "filesystem", "uri": "file:///x.png"}, _ctx(tmp_path)
        )
    )
    assert "binary blob" in text
    assert "image/png" in text


async def test_fetch_mcp_resource_empty_contents(tmp_path):
    session = _FakeSession(response=_Response(contents=[]))
    manager = _FakeManager(
        servers=[_FakeStatus("filesystem")],
        sessions={"filesystem": session},
    )
    tool = FetchMcpResourceTool(manager)
    result = await tool.execute(
        {"server": "filesystem", "uri": "x://y"}, _ctx(tmp_path)
    )
    assert result.is_error is False
    assert result.content[0].text == ""


async def test_fetch_mcp_resource_missing_args(tmp_path):
    manager = _FakeManager(servers=[], sessions={})
    tool = FetchMcpResourceTool(manager)
    assert _err(await tool.execute({}, _ctx(tmp_path)))
    assert _err(
        await tool.execute({"server": "x"}, _ctx(tmp_path))
    )
    assert _err(await tool.execute({"uri": "x"}, _ctx(tmp_path)))


async def test_fetch_mcp_resource_aborts(tmp_path):
    manager = _FakeManager(servers=[_FakeStatus("filesystem")], sessions={})
    tool = FetchMcpResourceTool(manager)
    ctx = _ctx(tmp_path)
    ctx.abort.set()
    msg = _err(
        await tool.execute(
            {"server": "filesystem", "uri": "x://y"}, ctx
        )
    )
    assert "aborted" in msg


async def test_fetch_mcp_resource_tool_class_is_read():
    tool = FetchMcpResourceTool(None)
    assert tool.tool_class == "read"


async def test_fetch_mcp_resource_no_side_effect():
    tool = FetchMcpResourceTool(None)
    assert tool.side_effect is False
