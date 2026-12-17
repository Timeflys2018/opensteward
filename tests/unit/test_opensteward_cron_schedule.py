"""调度表达式与下次到期计算。

三种形式覆盖"定时盯事"的实际说法（"每小时""每天早上七点半""明天下午三点提醒我"），
不做五段式 cron 解析——那是给运维用的。

补跑规则是这一层最容易做错的地方：停机一天后补发 24 条"过期结论"是制造噪音，
所以只补一次，其余记 missed。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from opensteward.scheduling.schedule import (
    ScheduleError,
    next_due,
    parse_schedule,
    runs_to_backfill,
)

TZ = timezone(timedelta(hours=8))


def _at(y: int, mo: int, d: int, h: int, mi: int, tz: timezone = TZ) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=tz)


class TestParse:
    def test_every_minutes(self) -> None:
        spec = parse_schedule("every", "5m")

        assert spec.kind == "every"
        assert spec.timedelta == timedelta(minutes=5)

    def test_every_hours_and_days(self) -> None:
        assert parse_schedule("every", "2h").timedelta == timedelta(hours=2)
        assert parse_schedule("every", "1d").timedelta == timedelta(days=1)

    def test_daily_time(self) -> None:
        spec = parse_schedule("daily", "07:30")

        assert spec.kind == "daily"
        assert (spec.hour, spec.minute) == (7, 30)

    def test_once_iso(self) -> None:
        spec = parse_schedule("once", "2026-12-06T20:00:00+08:00")

        assert spec.kind == "once"
        assert spec.at == _at(2026, 12, 6, 20, 0)

    @pytest.mark.parametrize(
        "kind,value",
        [
            ("every", "5"),
            ("every", "0m"),
            ("every", "-5m"),
            ("every", "5x"),
            ("daily", "7:30 pm"),
            ("daily", "25:00"),
            ("daily", "07:60"),
            ("once", "not-a-time"),
            ("hourly", "1h"),
        ],
    )
    def test_invalid_is_rejected(self, kind: str, value: str) -> None:
        with pytest.raises(ScheduleError):
            parse_schedule(kind, value)

    def test_once_naive_uses_job_timezone(self) -> None:
        spec = parse_schedule("once", "2026-12-06T20:00:00", timezone_name="Asia/Shanghai")

        assert spec.at.isoformat() == "2026-12-06T20:00:00+08:00"


class TestNextDue:
    def test_every_counts_from_now(self) -> None:
        spec = parse_schedule("every", "10m")
        now = _at(2026, 12, 6, 9, 0)

        assert next_due(spec, now=now, tz=TZ) == now + timedelta(minutes=10)

    def test_daily_same_day_when_still_ahead(self) -> None:
        spec = parse_schedule("daily", "07:30")
        now = _at(2026, 12, 6, 6, 0)

        assert next_due(spec, now=now, tz=TZ) == _at(2026, 12, 6, 7, 30)

    def test_daily_rolls_to_tomorrow_after_the_time(self) -> None:
        spec = parse_schedule("daily", "07:30")
        now = _at(2026, 12, 6, 8, 0)

        assert next_due(spec, now=now, tz=TZ) == _at(2026, 12, 7, 7, 30)

    def test_daily_rolls_across_month_boundary(self) -> None:
        spec = parse_schedule("daily", "07:30")
        now = _at(2026, 12, 31, 9, 0)

        assert next_due(spec, now=now, tz=TZ) == _at(2027, 1, 1, 7, 30)

    def test_daily_respects_timezone_offset(self) -> None:
        """同一时刻在不同时区的人眼里是"今天"还是"明天"不能搞错。"""
        spec = parse_schedule("daily", "07:30")
        # UTC 23:50 = 北京时间次日 07:50，已经过了 07:30，所以下一次是再下一天。
        now_utc = datetime(2026, 12, 6, 23, 50, tzinfo=timezone.utc)

        assert next_due(spec, now=now_utc, tz=TZ) == _at(2026, 12, 8, 7, 30)

    def test_once_in_the_past_is_returned_as_is(self) -> None:
        """过期的一次性任务要能被"发现已过期"，而不是悄悄推到未来。"""
        spec = parse_schedule("once", "2026-12-01T10:00:00+08:00")
        now = _at(2026, 12, 6, 9, 0)

        assert next_due(spec, now=now, tz=TZ) == _at(2026, 12, 1, 10, 0)


class TestBackfill:
    def test_missed_window_reports_how_many_were_skipped(self) -> None:
        spec = parse_schedule("every", "1h")
        anchor = _at(2026, 12, 5, 0, 0)
        now = _at(2026, 12, 6, 0, 0)  # 停机一天

        backfill = runs_to_backfill(spec, last_due=anchor, now=now)

        assert backfill.run_now is True, "恢复后仍要跑一次当前检查"
        assert backfill.missed >= 20, "其余过期次数要计数，用于记 missed"
        assert backfill.missed <= 24

    def test_short_delay_does_not_report_misses(self) -> None:
        spec = parse_schedule("every", "1h")
        anchor = _at(2026, 12, 6, 9, 0)
        now = _at(2026, 12, 6, 9, 1)

        backfill = runs_to_backfill(spec, last_due=anchor, now=now)

        assert backfill.run_now is True
        assert backfill.missed == 0
