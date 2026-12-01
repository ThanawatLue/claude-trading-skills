from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_parse_shiller_date_handles_jan_oct_nov_dec():
    from dashboard.services.valuation_service import parse_shiller_date

    assert parse_shiller_date(2026.01) == "2026-01-01"
    assert parse_shiller_date(2026.1) == "2026-10-01"
    assert parse_shiller_date(2026.10) == "2026-10-01"
    assert parse_shiller_date(2026.11) == "2026-11-01"
    assert parse_shiller_date(2025.12) == "2025-12-01"


def test_get_market_cape_trend_computes_stats_and_caches(tmp_path: Path):
    from dashboard.services import valuation_service

    # Build a synthetic Shiller DataFrame (120+ rows)
    rows = []
    for yr in range(2015, 2026):
        for mo in range(1, 13):
            shiller_d = float(f"{yr}.{mo:02d}")
            cape_val = 22.0 + (yr - 2015) * 1.5 + (mo * 0.05)
            rows.append(
                {"Date": shiller_d, "P": 2000.0 + (yr - 2015) * 400, "E": 100.0, "CAPE": cape_val}
            )
    df_mock = pd.DataFrame(rows)

    cache_file = tmp_path / "cape_cache.json"
    with (
        patch.object(valuation_service, "CAPE_CACHE_PATH", cache_file),
        patch.object(valuation_service, "_fetch_shiller_dataframe", return_value=df_mock),
    ):
        res = valuation_service.get_market_cape_trend(months=60, allow_network=True)
        # Second call with network disabled should hit valid cache cleanly
        res_cached = valuation_service.get_market_cape_trend(months=24, allow_network=False)

    assert res["ok"] is True
    assert res["source"] == "Yale / Shiller (shillerdata.com)"
    assert res["current_cape"] > 35.0
    assert res["zone"] == "EXPENSIVE"
    assert len(res["series"]) == 60
    assert res["series"][-1]["time"] == "2025-12-01"
    assert cache_file.exists()
    assert res_cached["ok"] is True
    assert len(res_cached["series"]) == 24


def test_get_stock_valuation_computes_forward_pe_and_5y_bands(tmp_path: Path):
    from dashboard.services import valuation_service

    # Build 5 years of annual EPS in income_stmt
    eps_dates = [
        pd.Timestamp("2025-12-31"),
        pd.Timestamp("2024-12-31"),
        pd.Timestamp("2023-12-31"),
        pd.Timestamp("2022-12-31"),
        pd.Timestamp("2021-12-31"),
    ]
    income_stmt = pd.DataFrame(
        {d: [2.0 + i * 0.25] for i, d in enumerate(reversed(eps_dates))},
        index=["Diluted EPS"],
    )

    # Build ~5y monthly-like price history across 2021-2026
    hist_dates = pd.date_range("2021-01-15", "2026-11-15", freq="ME")
    hist_df = pd.DataFrame(
        {"Close": [30.0 + (i % 12) * 1.5 for i in range(len(hist_dates))]},
        index=hist_dates,
    )

    mock_ticker = MagicMock()
    mock_ticker.info = {
        "trailingPE": 12.0,
        "forwardPE": 10.0,
        "trailingEps": 3.0,
        "forwardEps": 3.6,
        "pegRatio": 0.9,
        "priceToBook": 1.4,
        "currentPrice": 36.0,
        "currency": "THB",
    }
    mock_ticker.income_stmt = income_stmt
    mock_ticker.history.return_value = hist_df

    cache_dir = tmp_path / "val_cache"
    with (
        patch.object(valuation_service, "VALUATION_CACHE_DIR", cache_dir),
        patch("yfinance.Ticker", return_value=mock_ticker),
    ):
        val = valuation_service.get_stock_valuation("PTT.BK", allow_network=True)

    assert val["ok"] is True
    assert val["symbol"] == "PTT.BK"
    assert val["trailing_pe"] == 12.0
    assert val["forward_pe"] == 10.0
    assert val["pe_mean_5y"] is not None
    assert val["pe_low_band"] < val["pe_mean_5y"] < val["pe_high_band"]
    assert val["implied_cheap_price"] < val["implied_fair_price"] < val["implied_expensive_price"]
    assert val["implied_forward_fair_price"] is not None
    assert val["valuation_signal"] in (
        "UNDERVALUED",
        "ATTRACTIVE_GROWTH",
        "FAIR",
        "OVERVALUED",
    )
    assert isinstance(val["pe_series"], list)
    assert len(val["pe_series"]) > 10
    assert val["pe_series"] == sorted(val["pe_series"], key=lambda x: x["time"])
    assert isinstance(val["pe_series"][0]["value"], float)


def test_flask_valuation_and_cape_endpoints():
    from dashboard import app as dash_app

    sample_val = {
        "ok": True,
        "symbol": "PTT.BK",
        "trailing_pe": 7.53,
        "forward_pe": 10.05,
        "pe_mean_5y": 11.2,
        "valuation_signal": "UNDERVALUED",
    }
    sample_cape = {
        "ok": True,
        "current_cape": 39.37,
        "zone": "EXPENSIVE",
        "series": [{"time": "2026-11-01", "value": 39.37}],
    }
    client = dash_app.app.test_client()
    with (
        patch("dashboard.services.valuation_service.get_stock_valuation", return_value=sample_val),
        patch(
            "dashboard.services.valuation_service.get_market_cape_trend", return_value=sample_cape
        ),
    ):
        r1 = client.get("/api/valuation/PTT.BK")
        assert r1.status_code == 200
        assert json.loads(r1.data)["forward_pe"] == 10.05

        r2 = client.get("/api/market-cape?months=120")
        assert r2.status_code == 200
        assert json.loads(r2.data)["current_cape"] == 39.37
