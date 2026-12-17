"""CDP 通道：命令配对、超时与错误映射。

三条会真出问题的：

- **响应按 id 配对**：CDP 是双向多路复用，靠 id 认领。配错一次，后面对话全错位。
- **超时**：页面卡住时不能把整个工具调用挂死，必须给出"哪个方法超时了"。
- **错误原样带出**：`{"code": -32000, "message": "Cannot navigate to invalid URL"}`
  这种信息是模型自我纠正的唯一依据，翻译成"失败了"就没用了。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from opensteward.browser.driver import CDPError, CDPSession, CDPTimeoutError


class FakeChannel:
    """可编程的传输替身：记录发出去的命令，按脚本回响应。"""

    def __init__(self, script: dict[str, dict] | None = None) -> None:
        self.sent: list[dict] = []
        self._incoming: asyncio.Queue[str] = asyncio.Queue()
        self._script = script or {}
        self.closed = False

    async def send(self, text: str) -> None:
        cmd = json.loads(text)
        self.sent.append(cmd)
        reply = self._script.get(cmd["method"], {"result": {}})
        if reply is not None:
            await self._incoming.put(json.dumps({"id": cmd["id"], **reply}))

    async def recv(self) -> str:
        return await self._incoming.get()

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_command_ids_increase_and_pair_correctly() -> None:
    channel = FakeChannel({"Page.navigate": {"result": {"frameId": "F1"}}})
    session = CDPSession(channel)

    first = await session.call("Page.navigate", {"url": "data:text/html,hi"})
    second = await session.call("Runtime.evaluate", {"expression": "1"})

    assert [c["id"] for c in channel.sent] == [1, 2]
    assert first == {"frameId": "F1"}
    assert second == {}


@pytest.mark.asyncio
async def test_out_of_order_responses_are_matched_by_id() -> None:
    """事件与其它命令的响应会插进来，不能第一个收到的就当成自己的。"""

    class Interleaving(FakeChannel):
        async def send(self, text: str) -> None:
            cmd = json.loads(text)
            self.sent.append(cmd)
            await self._incoming.put(json.dumps({"method": "Page.loadEventFired", "params": {}}))
            if cmd["method"] == "B":
                await self._incoming.put(json.dumps({"id": cmd["id"], "result": {"ok": "b"}}))
            else:
                await self._incoming.put(json.dumps({"id": cmd["id"], "result": {"ok": "a"}}))

    session = CDPSession(Interleaving())
    a_task = asyncio.create_task(session.call("A"))
    b_task = asyncio.create_task(session.call("B"))

    a, b = await asyncio.gather(a_task, b_task)

    assert a == {"ok": "a"}
    assert b == {"ok": "b"}


@pytest.mark.asyncio
async def test_timeout_names_the_method() -> None:
    class Silent(FakeChannel):
        async def send(self, text: str) -> None:
            self.sent.append(json.loads(text))

    session = CDPSession(Silent())

    with pytest.raises(CDPTimeoutError) as exc:
        await session.call("Page.navigate", timeout=0.05)

    assert "Page.navigate" in str(exc.value)
    assert exc.value.method == "Page.navigate"


@pytest.mark.asyncio
async def test_error_keeps_original_code_and_message() -> None:
    channel = FakeChannel(
        {"Page.navigate": {"error": {"code": -32000, "message": "Cannot navigate to invalid URL"}}}
    )
    session = CDPSession(channel)

    with pytest.raises(CDPError) as exc:
        await session.call("Page.navigate", {"url": "nope"})

    assert exc.value.code == -32000
    assert "Cannot navigate to invalid URL" in str(exc.value)


@pytest.mark.asyncio
async def test_pending_command_fails_cleanly_when_channel_closes() -> None:
    class Dropping(FakeChannel):
        async def recv(self) -> str:
            raise ConnectionError("websocket closed")

    session = CDPSession(Dropping())

    with pytest.raises(CDPError) as exc:
        await session.call("Runtime.evaluate", timeout=1.0)

    assert "Runtime.evaluate" in str(exc.value)
