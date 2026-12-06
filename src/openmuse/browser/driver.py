"""CDP 通道：把 Chrome DevTools 协议包成"一次调用一个结果"。

为什么自己写而不用 Playwright：产品要用的就是用户机器上已有的浏览器，多装一套运行时
（Playwright 自带浏览器约 200 MB）只为几行协议不值当。这里只依赖极小的一组方法，
协议本身是稳定接口（实测 Protocol-Version 1.3）。

三条必须做对的：响应**按 id 配对**（CDP 是双向多路复用，还夹着事件）、**超时要说出方法名**、
**错误原样带出 code/msg**（那是模型自我纠正的唯一依据）。
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class CDPError(RuntimeError):
    """CDP 返回错误，或通道断开。保留原始 code/msg。"""

    def __init__(self, method: str, message: str, *, code: int | None = None) -> None:
        self.method = method
        self.code = code
        self.detail = message
        suffix = f"（code={code}）" if code is not None else ""
        super().__init__(f"{method} 失败：{message}{suffix}")


class CDPTimeoutError(TimeoutError):
    def __init__(self, method: str, timeout: float) -> None:
        self.method = method
        self.timeout = timeout
        super().__init__(f"{method} 超时（{timeout:.1f}s 未返回）")


class Channel(Protocol):
    async def send(self, text: str) -> None: ...

    async def recv(self) -> str: ...

    async def close(self) -> None: ...


class CDPSession:
    """一个页面（或浏览器）级别的 CDP 会话。"""

    def __init__(self, channel: Channel) -> None:
        self._channel = channel
        self._ids = itertools.count(1)
        # 存方法名：通道断开时要能说出**哪个命令**没完成，否则报错等于没报。
        self._pending: dict[int, tuple[str, asyncio.Future[dict[str, Any]]]] = {}
        self._events: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._reader: asyncio.Task[None] | None = None
        self._closed = False

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = 30.0,  # noqa: ASYNC109 - 超时是这层 API 的一部分
    ) -> dict[str, Any]:
        if self._closed:
            raise CDPError(method, "会话已关闭")
        self._ensure_reader()
        call_id = next(self._ids)
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[call_id] = (method, future)
        try:
            import json

            payload = json.dumps({"id": call_id, "method": method, "params": params or {}})
            await self._channel.send(payload)
            return await asyncio.wait_for(future, timeout=timeout)
        except TimeoutError as exc:
            self._pending.pop(call_id, None)
            raise CDPTimeoutError(method, timeout) from exc
        finally:
            self._pending.pop(call_id, None)

    async def next_event(self, *, timeout: float = 5.0) -> dict[str, Any]:  # noqa: ASYNC109
        return await asyncio.wait_for(self._events.get(), timeout=timeout)

    def _ensure_reader(self) -> None:
        if self._reader is None or self._reader.done():
            self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        import json

        while not self._closed:
            try:
                raw = await self._channel.recv()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - 通道断了，所有等待者都要醒来
                self._fail_all(f"通道断开：{type(exc).__name__}: {exc}")
                return
            try:
                message = json.loads(raw)
            except ValueError:
                logger.debug("忽略无法解析的 CDP 帧")
                continue

            call_id = message.get("id")
            if call_id is not None:
                entry = self._pending.pop(int(call_id), None)
                if entry is None:
                    continue
                _method, future = entry
                if future.done():
                    continue
                error = message.get("error")
                if error:
                    future.set_exception(
                        CDPError(
                            str(error.get("method") or "call"),
                            str(error.get("message") or "未知错误"),
                            code=error.get("code"),
                        )
                    )
                else:
                    future.set_result(dict(message.get("result") or {}))
                continue

            if message.get("method"):
                with contextlib.suppress(asyncio.QueueFull):
                    self._events.put_nowait(message)

    def _fail_all(self, reason: str) -> None:
        for method, future in list(self._pending.values()):
            if not future.done():
                future.set_exception(CDPError(method, reason))
        self._pending.clear()

    async def close(self) -> None:
        self._closed = True
        if self._reader is not None:
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reader
        with contextlib.suppress(Exception):
            await self._channel.close()
