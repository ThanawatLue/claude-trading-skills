"""Offline unit tests for scripts/free_fundamentals.py (SEC EDGAR US + yfinance TH)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from scripts import free_fundamentals as ff


def _sample_sec_facts() -> dict:
    # Includes BOTH 9-month YTD (270d) and 3-month Q3 (90d) on the same end date;
    # parser MUST pick only single-quarter (70..115 days).
    return {
        "entityName": "Example Corp",
        "facts": {
            "us-gaap": {
                "EarningsPerShareDiluted": {
                    "units": {
                        "USD/shares": [
                            # Prior year Q2
                            {
                                "start": "2025-04-01",
                                "end": "2025-06-30",
                                "val": 1.00,
                                "form": "10-Q",
                                "filed": "2025-08-01",
                            },
                            # Prior year Q3
                            {
                                "start": "2025-07-01",
                                "end": "2025-09-30",
                                "val": 1.20,
                                "form": "10-Q",
                                "filed": "2025-11-01",
                            },
                            # Current year Q2 (YoY = +20%)
                            {
                                "start": "2026-04-01",
                                "end": "2026-06-30",
                                "val": 1.20,
                                "form": "10-Q",
                                "filed": "2026-08-01",
                            },
                            # Current year Q3 single-quarter (YoY = +50%, accelerating!)
                            {
                                "start": "2026-07-01",
                                "end": "2026-09-30",
                                "val": 1.80,
                                "form": "10-Q",
                                "filed": "2026-11-01",
                            },
                            # 9-month YTD trap on the exact same end date — MUST be ignored
                            {
                                "start": "2026-01-01",
                                "end": "2026-09-30",
                                "val": 5.50,
                                "form": "10-Q",
                                "filed": "2026-11-05",
                            },
                        ]
                    }
                },
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-07-01",
                                "end": "2025-09-30",
                                "val": 1000.0,
                                "form": "10-Q",
                                "filed": "2025-11-01",
                            },
                            {
                                "start": "2026-07-01",
                                "end": "2026-09-30",
                                "val": 1250.0,
                                "form": "10-Q",
                                "filed": "2026-11-01",
                            },
                        ]
                    }
                },
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-07-01",
                                "end": "2025-09-30",
                                "val": 200.0,
                                "form": "10-Q",
                                "filed": "2025-11-01",
                            },
                            {
                                "start": "2026-07-01",
                                "end": "2026-09-30",
                                "val": 300.0,
                                "form": "10-Q",
                                "filed": "2026-11-01",
                            },
                        ]
                    }
                },
            }
        },
    }


def test_parse_sec_companyfacts_separates_quarter_from_ytd_and_detects_accel() -> None:
    rec = ff.parse_sec_companyfacts("AAPL", _sample_sec_facts())
    assert rec is not None
    assert rec["symbol"] == "AAPL"
    assert rec["market"] == "US"
    assert rec["source"] == "sec_edgar"
    assert rec["latest_period_end"] == "2026-09-30"
    assert rec["eps_latest"] == 1.80  # NOT 5.50 YTD
    assert rec["eps_yoy_pct"] == 50.0
    assert rec["rev_latest"] == 1250.0
    assert rec["rev_yoy_pct"] == 25.0
    assert rec["net_income_latest"] == 300.0
    assert rec["net_income_yoy_pct"] == 50.0
    assert rec["eps_accelerating"] == 1
    assert 0.0 < rec["quality_score"] <= 10.0


def test_parse_yfinance_quarterly_income_computes_th_yoy() -> None:
    cols = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])
    df = pd.DataFrame(
        {
            cols[0]: [1200.0, 945.0, 0.35],
            cols[1]: [1100.0, 900.0, 0.30],
            cols[2]: [1050.0, 880.0, 0.29],
            cols[3]: [1020.0, 700.0, 0.24],
            cols[4]: [1000.0, 700.0, 0.25],
        },
        index=["Total Revenue", "Net Income", "Diluted EPS"],
    )
    rec = ff.parse_yfinance_quarterly_income("OSP.BK", "TH", df)
    assert rec is not None
    assert rec["symbol"] == "OSP.BK"
    assert rec["market"] == "TH"
    assert rec["source"] == "yfinance"
    assert rec["rev_yoy_pct"] == 20.0
    assert rec["net_income_yoy_pct"] == 35.0
    assert rec["eps_yoy_pct"] == 40.0
    assert 0.0 < rec["quality_score"] <= 10.0


def test_upsert_and_get_cached_fundamentals_round_trip(tmp_path: Path) -> None:
    db_path = tmp_path / "market_cache.db"
    rec = ff.parse_sec_companyfacts("MSFT", _sample_sec_facts())
    assert rec is not None
    inserted = ff.upsert_fundamentals([rec], db_path=db_path)
    assert inserted == 1

    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        found = ff.get_cached_fundamentals(conn, "MSFT")
        missing = ff.get_cached_fundamentals(conn, "NOPE")

    assert found is not None
    assert found["eps_yoy_pct"] == 50.0
    assert missing is None

    # Graceful fallback on DB without table
    with sqlite3.connect(":memory:") as empty_conn:
        assert ff.get_cached_fundamentals(empty_conn, "MSFT") is None
