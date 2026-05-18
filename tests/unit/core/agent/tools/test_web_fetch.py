from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
import respx

from pyclaw.core.agent.tools.registry import ToolContext
from pyclaw.core.agent.tools.web_fetch import WebFetchTool
from pyclaw.infra.settings import WebFetchSettings


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(
        workspace_id="default",
        workspace_path=tmp_path,
        session_id="s1",
    )


def _settings(**overrides) -> WebFetchSettings:
    return WebFetchSettings(**overrides)


def _text_block(result):
    blocks = result.content
    assert blocks, "ToolResult must have content blocks"
    return blocks[0].text


@respx.mock
async def test_web_fetch_returns_markdown_for_html(tmp_path):
    respx.get("https://example.com/page").mock(
        return_value=httpx.Response(
            200,
            text="<html><body><h1>Hello</h1><p>world</p></body></html>",
        )
    )
    tool = WebFetchTool(_settings())
    try:
        result = await tool.execute({"url": "https://example.com/page"}, _ctx(tmp_path))
    finally:
        await tool.aclose()
    assert result.is_error is False
    text = _text_block(result)
    assert "Hello" in text
    assert "world" in text


async def test_web_fetch_rejects_disallowed_scheme(tmp_path):
    tool = WebFetchTool(_settings(allowed_schemes=["https"]))
    try:
        result = await tool.execute({"url": "file:///etc/passwd"}, _ctx(tmp_path))
    finally:
        await tool.aclose()
    assert result.is_error is True
    assert "scheme" in _text_block(result)
    assert "'file'" in _text_block(result)


async def test_web_fetch_allows_http_when_configured(tmp_path):
    with respx.mock:
        respx.get("http://example.com/page").mock(
            return_value=httpx.Response(200, text="<p>plain</p>")
        )
        tool = WebFetchTool(_settings(allowed_schemes=["https", "http"]))
        try:
            result = await tool.execute(
                {"url": "http://example.com/page"}, _ctx(tmp_path)
            )
        finally:
            await tool.aclose()
    assert result.is_error is False


async def test_web_fetch_rejects_disallowed_domain(tmp_path):
    tool = WebFetchTool(_settings(allowed_domains=["docs.python.org"]))
    try:
        result = await tool.execute(
            {"url": "https://attacker.example.com/page"}, _ctx(tmp_path)
        )
    finally:
        await tool.aclose()
    assert result.is_error is True
    assert "host" in _text_block(result)


@respx.mock
async def test_web_fetch_passes_through_allowlisted_domain(tmp_path):
    respx.get("https://docs.python.org/3/").mock(
        return_value=httpx.Response(200, text="<p>ok</p>")
    )
    tool = WebFetchTool(_settings(allowed_domains=["docs.python.org"]))
    try:
        result = await tool.execute(
            {"url": "https://docs.python.org/3/"}, _ctx(tmp_path)
        )
    finally:
        await tool.aclose()
    assert result.is_error is False


@respx.mock
async def test_web_fetch_truncates_at_max_chars(tmp_path):
    body = "<p>" + ("x" * 100_000) + "</p>"
    respx.get("https://example.com/big").mock(
        return_value=httpx.Response(200, text=body)
    )
    tool = WebFetchTool(_settings(max_chars=500))
    try:
        result = await tool.execute({"url": "https://example.com/big"}, _ctx(tmp_path))
    finally:
        await tool.aclose()
    assert result.is_error is False
    text = _text_block(result)
    assert "[truncated]" in text
    body_only = text.split("\n\n…[truncated]")[0]
    assert len(body_only) <= 500


@respx.mock
async def test_web_fetch_request_max_chars_overrides_when_smaller(tmp_path):
    body = "<p>" + ("y" * 10_000) + "</p>"
    respx.get("https://example.com/cap").mock(
        return_value=httpx.Response(200, text=body)
    )
    tool = WebFetchTool(_settings(max_chars=200_000))
    try:
        result = await tool.execute(
            {"url": "https://example.com/cap", "max_chars": 100},
            _ctx(tmp_path),
        )
    finally:
        await tool.aclose()
    text = _text_block(result)
    assert "[truncated]" in text
    body_only = text.split("\n\n…[truncated]")[0]
    assert len(body_only) <= 100


@respx.mock
async def test_web_fetch_propagates_4xx_as_error(tmp_path):
    respx.get("https://example.com/missing").mock(
        return_value=httpx.Response(404, text="not found")
    )
    tool = WebFetchTool(_settings())
    try:
        result = await tool.execute(
            {"url": "https://example.com/missing"}, _ctx(tmp_path)
        )
    finally:
        await tool.aclose()
    assert result.is_error is True
    assert "HTTP 404" in _text_block(result)


@respx.mock
async def test_web_fetch_handles_timeout(tmp_path):
    respx.get("https://example.com/slow").mock(
        side_effect=httpx.TimeoutException("simulated")
    )
    tool = WebFetchTool(_settings(timeout_seconds=0.1))
    try:
        result = await tool.execute(
            {"url": "https://example.com/slow"}, _ctx(tmp_path)
        )
    finally:
        await tool.aclose()
    assert result.is_error is True
    assert "timeout" in _text_block(result).lower()


@respx.mock
async def test_web_fetch_handles_connect_error(tmp_path):
    respx.get("https://example.com/dead").mock(
        side_effect=httpx.ConnectError("simulated connect failure")
    )
    tool = WebFetchTool(_settings())
    try:
        result = await tool.execute(
            {"url": "https://example.com/dead"}, _ctx(tmp_path)
        )
    finally:
        await tool.aclose()
    assert result.is_error is True
    assert "connection" in _text_block(result).lower()


async def test_web_fetch_rejects_missing_url(tmp_path):
    tool = WebFetchTool(_settings())
    try:
        result = await tool.execute({}, _ctx(tmp_path))
    finally:
        await tool.aclose()
    assert result.is_error is True
    assert "'url' is required" in _text_block(result)


async def test_web_fetch_rejects_malformed_url(tmp_path):
    tool = WebFetchTool(_settings())
    try:
        result = await tool.execute({"url": "not-a-url"}, _ctx(tmp_path))
    finally:
        await tool.aclose()
    assert result.is_error is True
    assert "malformed" in _text_block(result).lower()


async def test_web_fetch_aborts_on_abort_event(tmp_path):
    tool = WebFetchTool(_settings())
    ctx = _ctx(tmp_path)
    ctx.abort.set()
    try:
        result = await tool.execute({"url": "https://example.com/page"}, ctx)
    finally:
        await tool.aclose()
    assert result.is_error is True
    assert "aborted" in _text_block(result)


async def test_web_fetch_tool_class_is_read():
    assert WebFetchTool(_settings()).tool_class == "read"


async def test_web_fetch_no_side_effect():
    assert WebFetchTool(_settings()).side_effect is False


@respx.mock
async def test_web_fetch_strips_script_and_style(tmp_path):
    body = (
        "<html><body>"
        "<script>alert(1)</script>"
        "<style>p{color:red}</style>"
        "<p>visible</p>"
        "</body></html>"
    )
    respx.get("https://example.com/strip").mock(
        return_value=httpx.Response(200, text=body)
    )
    tool = WebFetchTool(_settings())
    try:
        result = await tool.execute(
            {"url": "https://example.com/strip"}, _ctx(tmp_path)
        )
    finally:
        await tool.aclose()
    text = _text_block(result)
    assert "visible" in text
    assert "alert(1)" not in text
    assert "color:red" not in text
