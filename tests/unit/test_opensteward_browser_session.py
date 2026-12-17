"""浏览器进程管理：惰性、复用、可关停、截图不无限堆积。

四条都是"不做就会难受"的性质：不做惰性就白占内存；不做复用就丢掉登录态；
不做关停就在用户机器上留孤儿 Chrome；不做保留上限就把磁盘写满。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from opensteward.browser.session import (
    BrowserSession,
    BrowserUnavailableError,
    ShotStore,
    find_browser,
)


class FakeProcess:
    def __init__(self) -> None:
        self.terminated = False
        self.killed = False

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True

    def wait(self, timeout: float | None = None) -> int:
        return 0


class FakeChannel:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, text: str) -> None:
        self.sent.append(text)

    async def recv(self) -> str:
        await asyncio.sleep(3600)
        return "{}"

    async def close(self) -> None:
        return None


def _session(tmp_path: Path, *, launches: list[list[str]], process: FakeProcess) -> BrowserSession:
    session = BrowserSession(
        data_root=tmp_path,
        executable="/usr/bin/true",
    )
    session._launch = lambda cmd: (launches.append(cmd), process)[1]  # type: ignore[assignment]
    session._wait_endpoint = lambda port: {"Browser": "fake"}  # type: ignore[assignment]
    session._connect = lambda url: _async_value(FakeChannel())  # type: ignore[assignment]
    BrowserSession._page_ws_url = staticmethod(  # type: ignore[method-assign]
        lambda port: "ws://fake/devtools/page/x"
    )
    return session


async def _async_value(value):
    return value


class TestLazyAndReuse:
    @pytest.mark.asyncio
    async def test_does_not_start_until_used(self, tmp_path: Path) -> None:
        launches: list[list[str]] = []
        session = _session(tmp_path, launches=launches, process=FakeProcess())

        assert session.started is False
        assert launches == []

    @pytest.mark.asyncio
    async def test_starts_once_and_reuses(self, tmp_path: Path) -> None:
        launches: list[list[str]] = []
        session = _session(tmp_path, launches=launches, process=FakeProcess())

        first = await session.ensure_started()
        second = await session.ensure_started()

        assert first is second
        assert len(launches) == 1, "第二个调用不该再开一个浏览器"
        assert "--headless=new" in launches[0][1]
        assert any(arg.startswith("--remote-debugging-port=") for arg in launches[0])
        assert any("profile" in arg for arg in launches[0])

    @pytest.mark.asyncio
    async def test_close_terminates_the_process(self, tmp_path: Path) -> None:
        process = FakeProcess()
        session = _session(tmp_path, launches=[], process=process)
        await session.ensure_started()

        await session.close()

        assert process.terminated is True
        assert session.started is False


class TestBrowserDiscovery:
    def test_explicit_path_wins(self, tmp_path: Path) -> None:
        fake = tmp_path / "my-chrome"
        fake.write_text("#!/bin/sh\n")
        fake.chmod(0o755)

        assert find_browser(str(fake)) == str(fake)

    def test_missing_browser_is_actionable(self, tmp_path: Path) -> None:
        with pytest.raises(BrowserUnavailableError) as exc:
            find_browser(str(tmp_path / "nope"))

        message = str(exc.value)
        assert "browser.executable" in message, "报错要指出怎么修，不能只说没找到"


class TestShotStore:
    def test_keeps_only_the_latest(self, tmp_path: Path) -> None:
        store = ShotStore(tmp_path / "shots", limit=3)

        for _ in range(5):
            store.save(b"\x89PNG\r\n\x1a\n" + b"x" * 8)

        files = sorted((tmp_path / "shots").glob("shot-*.png"))
        assert len(files) == 3, "截图不能无限堆积，否则跑几天就把磁盘写满"

    def test_returns_a_path_that_exists(self, tmp_path: Path) -> None:
        store = ShotStore(tmp_path / "shots")

        path = store.save(b"\x89PNGdata")

        assert path.is_file()
        assert path.suffix == ".png"
