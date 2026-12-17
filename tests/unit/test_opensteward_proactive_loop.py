"""主动记忆的后台循环：定期巡检、可关闭、可取消、单轮失败不致命。

三条会真出问题的：

- **关闭后必须零调用**：用户关掉主动记忆，就不能还在偷偷调模型。
- **取消后不留任务**：巡检是后台循环，产品关闭时要真的停下来。
- **一轮失败不能退出**：某个会话读失败是常态，循环死了就再也不记了。
"""

from __future__ import annotations

import asyncio

import pytest

from opensteward.memory.loop import ProactiveLoop
from zeyi.memory_scope import OwnerSpec

OWNER = OwnerSpec(web_user_ids=frozenset({"admin"}), identity="me")


class FakeSessions:
    def __init__(self, ids: list[str]) -> None:
        self._ids = ids
        self.calls: list[str] = []

    async def list_session_history(self, session_key: str, limit: int = 20):  # noqa: ARG002
        self.calls.append(session_key)

        class Summary:
            def __init__(self, sid: str) -> None:
                self.session_id = sid

        return [Summary(i) for i in self._ids]


class FakeExtractor:
    def __init__(self, *, fail_on: str | None = None) -> None:
        self.run: list[str] = []
        self._fail_on = fail_on

    async def run_once(self, session_id: str):
        if session_id == self._fail_on:
            raise RuntimeError("会话读失败")
        self.run.append(session_id)

        class Outcome:
            facts: list[str] = []
            skipped = False

        return Outcome()


def _loop(sessions: FakeSessions, extractor: FakeExtractor, *, enabled: bool) -> ProactiveLoop:
    return ProactiveLoop(
        store=object(),
        sessions=sessions,
        extractor=extractor,
        owner=OWNER,
        enabled=enabled,
        interval_s=0.01,
    )


class TestSwitch:
    @pytest.mark.asyncio
    async def test_disabled_does_not_touch_sessions_or_model(self) -> None:
        sessions = FakeSessions(["web:admin:s:1"])
        extractor = FakeExtractor()

        processed = await _loop(sessions, extractor, enabled=False).tick()

        assert processed == []
        assert extractor.run == [], "关闭后不能还在调模型"
        assert sessions.calls == [], "关闭后连会话都不该读"

    @pytest.mark.asyncio
    async def test_enabled_processes_each_session(self) -> None:
        sessions = FakeSessions(["web:admin:s:1", "web:admin:s:2"])
        extractor = FakeExtractor()

        processed = await _loop(sessions, extractor, enabled=True).tick()

        assert processed == ["web:admin:s:1", "web:admin:s:2"]
        assert extractor.run == ["web:admin:s:1", "web:admin:s:2"]
        assert sessions.calls == ["web:admin"]


class TestResilience:
    @pytest.mark.asyncio
    async def test_one_failure_does_not_stop_the_rest(self) -> None:
        sessions = FakeSessions(["web:admin:s:1", "web:admin:s:2"])
        extractor = FakeExtractor(fail_on="web:admin:s:1")

        processed = await _loop(sessions, extractor, enabled=True).tick()

        assert processed == ["web:admin:s:2"], "一个会话坏了不能连带别人"
        assert extractor.run == ["web:admin:s:2"]

    @pytest.mark.asyncio
    async def test_cancel_stops_the_loop(self) -> None:
        loop = _loop(FakeSessions(["web:admin:s:1"]), FakeExtractor(), enabled=True)
        task = asyncio.create_task(loop.run_forever())
        await asyncio.sleep(0.05)

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.done()

    @pytest.mark.asyncio
    async def test_wake_does_not_kill_the_loop(self) -> None:
        loop = _loop(FakeSessions(["web:admin:s:1"]), FakeExtractor(), enabled=True)
        task = asyncio.create_task(loop.run_forever())
        await asyncio.sleep(0.03)

        loop.wake()
        await asyncio.sleep(0.03)

        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
