"""调度表达式与到期计算。

三种形式覆盖用户的实际说法（"每小时""每天早上七点半""明天下午三点提醒我"），
不做五段式 cron 解析：那是给运维用的，而用户说的是人话。

补跑规则是这一层最容易做错的地方：停机一天后补发 24 条"过期结论"是在制造噪音。
所以恢复后只补一次，其余计数为 `missed`，写进运行历史让用户能解释。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "Asia/Shanghai"

_EVERY_RE = re.compile(r"^(\d+)([mhd])$")
_DAILY_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
_UNIT = {"m": "minutes", "h": "hours", "d": "days"}


class ScheduleError(ValueError):
    """调度表达式非法。文案要能直接展示给用户。"""


@dataclass(frozen=True)
class ScheduleSpec:
    kind: str
    raw: str
    timedelta: timedelta | None = None
    hour: int = 0
    minute: int = 0
    at: datetime | None = None


@dataclass(frozen=True)
class Backfill:
    run_now: bool
    missed: int


def parse_schedule(
    kind: str, value: str, *, timezone_name: str = DEFAULT_TIMEZONE
) -> ScheduleSpec:
    raw = (value or "").strip()
    if kind == "every":
        match = _EVERY_RE.match(raw)
        if not match:
            raise ScheduleError("间隔要写成 5m、2h 或 1d 这种形式（只能是正整数 + m/h/d）")
        amount = int(match.group(1))
        if amount <= 0:
            raise ScheduleError("间隔必须大于 0")
        unit = match.group(2)
        return ScheduleSpec(
            kind="every",
            raw=raw,
            timedelta=_delta(amount, unit),
        )

    if kind == "daily":
        match = _DAILY_RE.match(raw)
        if not match:
            raise ScheduleError("每天的时间要写成 07:30 这种形式")
        hour, minute = int(match.group(1)), int(match.group(2))
        if not (0 <= hour <= 23) or not (0 <= minute <= 59):
            raise ScheduleError("时间超出范围（小时 0–23，分钟 0–59）")
        return ScheduleSpec(kind="daily", raw=raw, hour=hour, minute=minute)

    if kind == "once":
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise ScheduleError("一次性任务的时间要写成 ISO 格式，例如 2026-12-06T20:00") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_zone(timezone_name))
        return ScheduleSpec(kind="once", raw=raw, at=parsed)

    raise ScheduleError(f"不支持的调度类型：{kind!r}（可用：every / daily / once）")


def _delta(amount: int, unit: str) -> timedelta:
    if unit == "m":
        return timedelta(minutes=amount)
    if unit == "h":
        return timedelta(hours=amount)
    return timedelta(days=amount)


def _zone(name: str) -> timezone | ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ScheduleError(f"时区不存在：{name}") from exc


def next_due(spec: ScheduleSpec, *, now: datetime, tz: tzinfo) -> datetime:
    """下一次该跑的时刻。`once` 已过期时原样返回——调用方据此判断"补跑一次然后完成"。"""
    if spec.kind == "every":
        assert spec.timedelta is not None
        return now + spec.timedelta

    if spec.kind == "daily":
        local = now.astimezone(tz)
        candidate = local.replace(hour=spec.hour, minute=spec.minute, second=0, microsecond=0)
        if candidate <= local:
            candidate += timedelta(days=1)
        return candidate

    assert spec.at is not None
    return spec.at


def resume_due(
    kind: str, value: str, timezone_name: str, *, now: datetime | None = None
) -> str | None:
    """恢复任务时的下次运行时间；一次性任务已过期则返回 None。

    这是**唯一**的恢复计算入口：`cron_resume` 与状态面板都调它。
    各写一份的后果已经出现过——一边把过去的时刻算成"立刻跑"，另一边不知道该怎么办。

    与调度器自己那条路径的区别要记住：**活跃任务**停机错过仍会补跑一次
    （`runs_to_backfill` 对 `once` 恒为 `run_now=True`）；而用户明确恢复一个
    已经过期的一次性任务，不该凭空跑一次——那不是补跑，是复活。
    """
    spec = parse_schedule(kind, value, timezone_name=timezone_name)
    moment = now or datetime.now(UTC)
    when = next_due(spec, now=moment, tz=_zone(timezone_name))
    if spec.kind == "once" and when <= moment:
        return None
    return when.isoformat()


def runs_to_backfill(
    spec: ScheduleSpec, *, last_due: datetime, now: datetime
) -> Backfill:
    """停机期间错过多次时：现在跑一次，其余记 missed。

    一次性任务没有"错过"的概念——它要么还没到，要么已经该跑（跑完即完成）。
    """
    if spec.kind == "once":
        return Backfill(run_now=True, missed=0)

    if last_due >= now:
        return Backfill(run_now=False, missed=0)

    if spec.kind == "every":
        assert spec.timedelta is not None
        overdue = now - last_due
        missed = max(0, int(overdue / spec.timedelta) - 1)
        return Backfill(run_now=True, missed=missed)

    missed = max(0, (now.date() - last_due.date()).days - 1)
    return Backfill(run_now=True, missed=missed)


def utc_now() -> datetime:
    return datetime.now(UTC)
