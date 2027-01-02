"""Zero-dependency market holiday calendar for US (NYSE/NASDAQ) and TH (SET).

Uses fixed timezone offsets (UTC+7 for TH, UTC-5 for US standard/EST) so no
external `tzdata` package is required on Windows or slim Linux containers.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

# NYSE / NASDAQ full-day closures (2025–2027)
US_MARKET_HOLIDAYS: frozenset[date] = frozenset(
    {
        # 2025
        date(2025, 1, 1),  # New Year's Day
        date(2025, 1, 9),  # National Day of Mourning (Carter)
        date(2025, 1, 20),  # Martin Luther King Jr. Day
        date(2025, 2, 17),  # Presidents' Day
        date(2025, 4, 18),  # Good Friday
        date(2025, 5, 26),  # Memorial Day
        date(2025, 6, 19),  # Juneteenth
        date(2025, 7, 4),  # Independence Day
        date(2025, 9, 1),  # Labor Day
        date(2025, 11, 27),  # Thanksgiving Day
        date(2025, 12, 25),  # Christmas Day
        # 2026
        date(2026, 1, 1),  # New Year's Day
        date(2026, 1, 19),  # Martin Luther King Jr. Day
        date(2026, 2, 16),  # Presidents' Day
        date(2026, 4, 3),  # Good Friday
        date(2026, 5, 25),  # Memorial Day
        date(2026, 6, 19),  # Juneteenth
        date(2026, 7, 3),  # Independence Day (observed)
        date(2026, 9, 7),  # Labor Day
        date(2026, 11, 26),  # Thanksgiving Day
        date(2026, 12, 25),  # Christmas Day
        # 2027
        date(2027, 1, 1),  # New Year's Day
        date(2027, 1, 18),  # Martin Luther King Jr. Day
        date(2027, 2, 15),  # Presidents' Day
        date(2027, 3, 26),  # Good Friday
        date(2027, 5, 31),  # Memorial Day
        date(2027, 6, 18),  # Juneteenth (observed)
        date(2027, 7, 5),  # Independence Day (observed)
        date(2027, 9, 6),  # Labor Day
        date(2027, 11, 25),  # Thanksgiving Day
        date(2027, 12, 24),  # Christmas Day (observed)
    }
)

# Stock Exchange of Thailand (SET) holidays (2025–2027)
TH_MARKET_HOLIDAYS: frozenset[date] = frozenset(
    {
        # 2025
        date(2025, 1, 1),  # New Year's Day
        date(2025, 2, 12),  # Makha Bucha Day
        date(2025, 4, 7),  # Substitution for Chakri Memorial Day
        date(2025, 4, 14),  # Songkran Festival
        date(2025, 4, 15),  # Songkran Festival
        date(2025, 5, 1),  # National Labour Day
        date(2025, 5, 5),  # Substitution for Coronation Day
        date(2025, 5, 12),  # Substitution for Visakha Bucha Day
        date(2025, 6, 3),  # H.M. Queen Suthida's Birthday
        date(2025, 7, 10),  # Asalha Bucha Day
        date(2025, 7, 28),  # H.M. King Maha Vajiralongkorn's Birthday
        date(2025, 8, 12),  # Mother's Day
        date(2025, 10, 13),  # H.M. King Bhumibol Adulyadej Memorial Day
        date(2025, 10, 23),  # Chulalongkorn Day
        date(2025, 12, 5),  # Father's Day
        date(2025, 12, 10),  # Constitution Day
        date(2025, 12, 31),  # New Year's Eve
        # 2026
        date(2026, 1, 1),  # New Year's Day
        date(2026, 1, 2),  # Special holiday (New Year bridge)
        date(2026, 3, 3),  # Makha Bucha Day
        date(2026, 4, 6),  # Chakri Memorial Day
        date(2026, 4, 13),  # Songkran Festival
        date(2026, 4, 14),  # Songkran Festival
        date(2026, 4, 15),  # Songkran Festival
        date(2026, 5, 1),  # National Labour Day
        date(2026, 5, 4),  # Coronation Day
        date(2026, 6, 1),  # Substitution for Visakha Bucha Day
        date(2026, 6, 3),  # H.M. Queen Suthida's Birthday
        date(2026, 7, 28),  # H.M. King Maha Vajiralongkorn's Birthday
        date(2026, 7, 29),  # Asalha Bucha Day
        date(2026, 8, 12),  # Mother's Day
        date(2026, 10, 13),  # H.M. King Bhumibol Adulyadej Memorial Day
        date(2026, 10, 23),  # Chulalongkorn Day
        date(2026, 12, 7),  # Substitution for Father's Day
        date(2026, 12, 10),  # Constitution Day
        date(2026, 12, 31),  # New Year's Eve
        # 2027
        date(2027, 1, 1),  # New Year's Day
        date(2027, 2, 22),  # Substitution for Makha Bucha Day
        date(2027, 4, 6),  # Chakri Memorial Day
        date(2027, 4, 13),  # Songkran Festival
        date(2027, 4, 14),  # Songkran Festival
        date(2027, 4, 15),  # Songkran Festival
        date(2027, 5, 3),  # Substitution for National Labour Day
        date(2027, 5, 4),  # Coronation Day
        date(2027, 5, 20),  # Visakha Bucha Day
        date(2027, 6, 3),  # H.M. Queen Suthida's Birthday
        date(2027, 7, 19),  # Asalha Bucha Day
        date(2027, 7, 28),  # H.M. King Maha Vajiralongkorn's Birthday
        date(2027, 8, 12),  # Mother's Day
        date(2027, 10, 13),  # H.M. King Bhumibol Adulyadej Memorial Day
        date(2027, 10, 25),  # Substitution for Chulalongkorn Day
        date(2027, 12, 6),  # Substitution for Father's Day
        date(2027, 12, 10),  # Constitution Day
        date(2027, 12, 31),  # New Year's Eve
    }
)


def _to_date(d: date | datetime) -> date:
    return d.date() if isinstance(d, datetime) else d


def is_market_holiday(d: date | datetime, market: str = "TH") -> bool:
    """Return True if ``d`` is a named exchange holiday (does NOT check weekends)."""
    target = _to_date(d)
    m = market.upper()
    if m == "US":
        return target in US_MARKET_HOLIDAYS
    return target in TH_MARKET_HOLIDAYS


def is_trading_day(d: date | datetime, market: str = "TH") -> bool:
    """Return True if ``d`` is a weekday (Mon–Fri) and not an exchange holiday."""
    target = _to_date(d)
    return target.weekday() < 5 and not is_market_holiday(target, market=market)


def next_trading_day(d: date | datetime, market: str = "TH") -> date:
    """Return the first trading day strictly after ``d``."""
    cur = _to_date(d) + timedelta(days=1)
    while not is_trading_day(cur, market=market):
        cur += timedelta(days=1)
    return cur


def market_local_date(now_utc: datetime, market: str = "TH") -> date:
    """Convert a UTC datetime to the exchange's local calendar date."""
    dt_utc = (
        now_utc.astimezone(timezone.utc)
        if now_utc.tzinfo is not None
        else now_utc.replace(tzinfo=timezone.utc)
    )
    offset_hours = -5 if market.upper() == "US" else 7
    return (dt_utc + timedelta(hours=offset_hours)).date()
