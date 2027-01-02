"""Unit tests for scripts.market_calendar (US NYSE/NASDAQ & TH SET holidays)."""

from __future__ import annotations

from datetime import date, datetime, timezone

from scripts.market_calendar import (
    is_market_holiday,
    is_trading_day,
    market_local_date,
    next_trading_day,
)


def test_us_holiday_and_trading_day_detection() -> None:
    assert is_market_holiday(date(2027, 1, 1), market="US") is True
    assert is_trading_day(date(2027, 1, 1), market="US") is False
    assert is_market_holiday(date(2026, 12, 25), market="US") is True
    # Weekends are NOT named holidays (keeps weekend unit tests safe)
    assert is_market_holiday(date(2027, 1, 2), market="US") is False
    assert is_trading_day(date(2027, 1, 2), market="US") is False
    # Regular Monday
    assert is_market_holiday(date(2027, 1, 4), market="US") is False
    assert is_trading_day(date(2027, 1, 4), market="US") is True


def test_th_holiday_and_trading_day_detection() -> None:
    assert is_market_holiday(date(2026, 4, 13), market="TH") is True
    assert is_market_holiday(date(2026, 4, 14), market="TH") is True
    assert is_market_holiday(date(2026, 4, 15), market="TH") is True
    assert is_market_holiday(date(2026, 12, 31), market="TH") is True
    assert is_market_holiday(date(2027, 1, 1), market="TH") is True
    assert is_market_holiday(date(2027, 1, 2), market="TH") is False
    assert is_trading_day(date(2027, 1, 2), market="TH") is False


def test_next_trading_day_skips_holidays_and_weekends() -> None:
    # US: Thu Dec 31 2026 -> skips Fri Jan 1 holiday + Sat Jan 2 + Sun Jan 3 -> Mon Jan 4 2027
    assert next_trading_day(date(2026, 12, 31), market="US") == date(2027, 1, 4)
    # TH: Sun Apr 12 2026 -> skips Songkran Apr 13-15 -> Thu Apr 16 2026
    assert next_trading_day(date(2026, 4, 12), market="TH") == date(2026, 4, 16)
    # TH: Wed Dec 30 2026 -> skips Thu Dec 31 + Fri Jan 1 + Sat/Sun -> Mon Jan 4 2027
    assert next_trading_day(date(2026, 12, 30), market="TH") == date(2027, 1, 4)


def test_market_local_date_fixed_offsets() -> None:
    # 2027-01-01 02:00 UTC is still 2026-12-31 21:00 EST in US, but 2027-01-01 09:00 ICT in TH
    dt = datetime(2027, 1, 1, 2, 0, tzinfo=timezone.utc)
    assert market_local_date(dt, market="US") == date(2026, 12, 31)
    assert market_local_date(dt, market="TH") == date(2027, 1, 1)
