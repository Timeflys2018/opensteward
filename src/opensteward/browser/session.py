"""浏览器进程：惰性启动、复用、关闭与截图目录。

三个决定：

- **惰性**：不调用任何 `browser_*` 就完全不占内存——大多数人只聊天、不逛网页。
- **复用**：一个进程内一个 Chrome。每次调用开一个新浏览器会丢掉"登录后的上下文"，
  而"登录后继续办事"正是要它的原因。
- **可测**：进程启动与 ws 连接都走可注入的工厂，所以单测不需要真 Chrome；
  真 Chrome 留给集成层。
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import socket
import subprocess
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from opensteward.browser.driver import CDPError, CDPSession

logger = logging.getLogger(__name__)

DEFAULT_SHOT_LIMIT = 50

_SHOT_SEQ = itertools.count(1)
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class BrowserUnavailableError(RuntimeError):
    """本机找不到可用的浏览器。"""


def find_browser(explicit: str | None = None) -> str:
    """按显式配置 → 环境变量 → 常见路径 → PATH 的顺序找可执行文件。"""
    if explicit:
        # 显式配置是权威：指定了却不可用就报错，不静默换用别的浏览器。
        if Path(explicit).is_file() and os.access(explicit, os.X_OK):
            return explicit
        raise BrowserUnavailableError(
            f"配置里指定的浏览器不可用：{explicit}。请修正 `browser.executable`，"
            "或删掉该配置让产品自动查找。"
        )

    candidates = [
        os.environ.get("OPENSTEWARD_BROWSER"),
        MAC_CHROME,
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise BrowserUnavailableError(
        "找不到可用的浏览器。可安装 Google Chrome，或在配置的 `browser.executable` 里"
        "指定浏览器可执行文件路径。"
    )


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_endpoint(port: int, *, timeout: float = 15.0) -> dict[str, Any]:
    deadline = asyncio.get_event_loop().time() + timeout if False else None  # noqa: F841
    import time

    end = time.time() + timeout
    last: Exception | None = None
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1) as r:
                payload: dict[str, Any] = json.loads(r.read())
                return payload
        except Exception as exc:  # noqa: BLE001 - 还没起来，继续等
            last = exc
            time.sleep(0.1)
    raise BrowserUnavailableError(f"浏览器没有在 {timeout:.0f}s 内就绪：{last}")


class Connector(Protocol):
    async def connect(self, url: str) -> Any: ...


@dataclass
class ShotStore:
    """截图目录：超过上限删最旧的。"""

    directory: Path
    limit: int = DEFAULT_SHOT_LIMIT

    def save(self, data: bytes) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        import time

        # 毫秒级时间戳会撞：同一毫秒连拍两张，后一张会覆盖前一张。
        seq = next(_SHOT_SEQ)
        path = self.directory / f"shot-{int(time.time() * 1000)}-{seq:04d}.png"
        path.write_bytes(data)
        self._trim()
        return path

    def _trim(self) -> None:
        shots = sorted(self.directory.glob("shot-*.png"))
        for stale in shots[: max(0, len(shots) - self.limit)]:
            stale.unlink(missing_ok=True)


@dataclass
class BrowserSession:
    """一个进程内唯一的浏览器实例。"""

    data_root: Path
    executable: str | None = None
    shot_limit: int = DEFAULT_SHOT_LIMIT
    _process: subprocess.Popen[bytes] | None = field(default=None, init=False)
    _port: int | None = field(default=None, init=False)
    _session: CDPSession | None = field(default=None, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)
    _connect: Callable[[str], Any] | None = None
    #: 注入点：单测用它替掉真 subprocess，避免测试依赖本机 Chrome。
    _launch: Callable[[list[str]], subprocess.Popen[bytes]] | None = None
    #: 注入点：等端点的实现（单测里不需要真端口）。
    _wait_endpoint: Callable[[int], Any] | None = None

    @property
    def shots(self) -> ShotStore:
        return ShotStore(self.data_root / "browser" / "shots", self.shot_limit)

    @property
    def started(self) -> bool:
        return self._process is not None

    async def ensure_started(self) -> CDPSession:
        async with self._lock:
            if self._session is not None:
                return self._session
            exe = find_browser(self.executable)
            port = _free_port()
            profile = self.data_root / "browser" / "profile"
            profile.mkdir(parents=True, exist_ok=True)
            cmd = [
                exe,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={profile}",
                f"--remote-debugging-port={port}",
                "about:blank",
            ]
            launcher = self._launch or (
                lambda c: subprocess.Popen(  # noqa: S603 - 路径来自 find_browser 的白名单
                    c, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
            )
            self._process = launcher(cmd)
            self._port = port
            (self._wait_endpoint or _wait_for_endpoint)(port)
            ws_url = self._page_ws_url(port)
            self._session = CDPSession(await self._open_channel(ws_url))
            return self._session

    async def _open_channel(self, ws_url: str) -> Any:
        if self._connect is not None:
            return self._connect(ws_url)
        import websockets

        return await websockets.connect(ws_url, max_size=None)

    @staticmethod
    def _page_ws_url(port: int) -> str:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
            pages: list[dict[str, Any]] = json.loads(r.read())
        for page in pages:
            if page.get("type") == "page":
                return str(page["webSocketDebuggerUrl"])
        raise CDPError("Page.list", "浏览器里没有可用标签页")

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
        if self._process is not None:
            self._process.terminate()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=5)
            self._process = None
        if self._port is not None:
            self._port = None


    def close_sync(self) -> None:
        """退出时的最后一道清理：atexit 不能 await，所以给一条同步路径。"""
        if self._process is not None:
            self._process.terminate()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None


def temp_profile_root() -> Path:
    return Path(tempfile.gettempdir()) / "opensteward-browser"
