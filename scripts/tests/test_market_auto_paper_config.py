"""Unit tests for US/TH auto-paper market overrides, TV breadth outlier filters, and Jules postmortem upgrades."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import jules_trader as jt  # noqa: E402
from scripts import run_daily_signal_pipeline as pipeline  # noqa: E402
from scripts import sync_automation_config_defaults as sync_cfg  # noqa: E402
from scripts.lib import tv_client  # noqa: E402


def test_resolve_market_auto_paper_config_isolates_us_and_th():
    cfg = pipeline.load_config(ROOT / "config" / "automation_config.template.yaml")

    th_paper = pipeline.resolve_market_auto_paper_config(cfg, "TH")
    us_paper = pipeline.resolve_market_auto_paper_config(cfg, "US")

    assert th_paper["board_lot_size"] == 100
    assert th_paper["shares"] == 100
    assert th_paper["account_size"] == 30000
    assert th_paper["fee_model"]["broker"] == "innovestx"
    assert th_paper["fee_model"]["commission_pct"] == 0.15

    assert us_paper["board_lot_size"] == 1
    assert us_paper["shares"] == 1
    assert us_paper["account_size"] == 1000
    assert us_paper["fee_model"]["broker"] == "us_zero_comm"
    assert us_paper["fee_model"]["commission_pct"] == 0.0
    assert us_paper["fee_model"]["vat_pct"] == 0.0


def test_resolve_market_auto_paper_config_legacy_us_fallback():
    legacy = {
        "market": "US",
        "auto_paper": {
            "board_lot_size": 100,
            "shares": 100,
            "fee_model": {"broker": "innovestx", "commission_pct": 0.15},
        },
    }
    us_paper = pipeline.resolve_market_auto_paper_config(legacy, "US")
    assert us_paper["board_lot_size"] == 1
    assert us_paper["shares"] == 1
    assert us_paper["fee_model"]["broker"] == "us_zero_comm"


def test_sync_automation_config_forces_market_overrides(tmp_path: Path):
    state_file = tmp_path / "automation_config.yaml"
    state_file.write_text(
        yaml.safe_dump({"market": "TH", "auto_paper": {"execute": True, "account_size": 30000}}),
        encoding="utf-8",
    )
    merged = sync_cfg.sync_config(
        ROOT / "config" / "automation_config.template.yaml", state_file, write=True
    )
    assert merged["auto_paper"]["execute"] is True
    assert merged["auto_paper"]["market_overrides"]["US"]["board_lot_size"] == 1
    assert merged["auto_paper"]["market_overrides"]["TH"]["board_lot_size"] == 100


def test_tv_breadth_filters_th_drs_us_otc_and_feed_outliers():
    fake_th = [
        {
            "symbol": "PTT.BK",
            "price": 32.0,
            "sma50": 30.0,
            "sma200": 31.0,
            "change_pct": 1.0,
            "avgVolume": 1_000_000,
            "rsi": 55.0,
            "perf_1m": 4.0,
            "perf_3m": 8.0,
            "sector": "Energy Minerals",
        },
        {
            "symbol": "AOT.BK",
            "price": 60.0,
            "sma50": 58.0,
            "sma200": 59.0,
            "change_pct": 0.5,
            "avgVolume": 500_000,
            "rsi": 52.0,
            "perf_1m": 2.0,
            "perf_3m": 5.0,
            "sector": "Transportation",
        },
        # DR certificate & warrant must be excluded from TH breadth
        {
            "symbol": "BRKB80.BK",
            "price": 10.0,
            "sma50": 12.0,
            "sma200": 12.0,
            "change_pct": -5.0,
            "avgVolume": 50_000,
            "rsi": 20.0,
            "perf_1m": -40.0,
            "perf_3m": -50.0,
            "sector": "Finance",
        },
        {
            "symbol": "PTT-W1.BK",
            "price": 2.0,
            "sma50": 3.0,
            "sma200": 3.0,
            "change_pct": -10.0,
            "avgVolume": 10_000,
            "rsi": 15.0,
            "perf_1m": -60.0,
            "perf_3m": -70.0,
            "sector": "Energy Minerals",
        },
    ]
    with patch.object(tv_client, "get_thai_stocks", return_value=fake_th):
        th_b = tv_client.get_tv_breadth("TH", min_price=1.0)
    assert th_b["total_stocks"] == 2
    assert th_b["pct_above_sma50"] == 100.0
    assert th_b["median_perf_1m"] == 3.0

    fake_us = [
        {
            "symbol": "AAPL",
            "board": "NASDAQ",
            "price": 200.0,
            "sma50": 190.0,
            "sma200": 180.0,
            "change_pct": 1.0,
            "avgVolume": 10_000_000,
            "rsi": 58.0,
            "perf_1m": 5.0,
            "perf_3m": 12.0,
            "sector": "Electronic Technology",
        },
        {
            "symbol": "MSFT",
            "board": "NASDAQ",
            "price": 400.0,
            "sma50": 390.0,
            "sma200": 380.0,
            "change_pct": 0.5,
            "avgVolume": 8_000_000,
            "rsi": 54.0,
            "perf_1m": 3.0,
            "perf_3m": 10.0,
            "sector": "Technology Services",
        },
        # Feed glitch outlier (>300% 1M perf) should not skew median_perf_1m
        {
            "symbol": "GLITCH",
            "board": "NYSE",
            "price": 50.0,
            "sma50": 45.0,
            "sma200": 40.0,
            "change_pct": 0.2,
            "avgVolume": 500_000,
            "rsi": 60.0,
            "perf_1m": 9999.0,
            "perf_3m": -99.0,
            "sector": "Producer Manufacturing",
        },
        # OTC ADR should be excluded completely
        {
            "symbol": "HTHIY",
            "board": "OTC",
            "price": 35.0,
            "sma50": 40.0,
            "sma200": 40.0,
            "change_pct": -3.0,
            "avgVolume": 100_000,
            "rsi": 30.0,
            "perf_1m": -45.0,
            "perf_3m": -50.0,
            "sector": "Producer Manufacturing",
        },
    ]
    with patch.object(tv_client, "get_us_stocks", return_value=fake_us):
        us_b = tv_client.get_tv_breadth("US", min_price=5.0)
    assert us_b["total_stocks"] == 3
    assert us_b["median_perf_1m"] == 4.0
    assert us_b["median_perf_3m"] == 11.0


def test_jules_trader_postmortem_gates_th_and_us():
    # 1. US OTC ADR ticker must be rejected
    us_otc = [
        {
            "symbol": "HTHIY",
            "board": "OTC",
            "price": 35.0,
            "stop": 33.0,
            "target": 40.0,
            "sector": "Producer Manufacturing",
            "score": 88.0,
            "source": "US Pullback (DIP_BUY)",
        }
    ]
    winner, reason = jt.evaluate_and_select_trade(
        candidates=us_otc,
        open_positions=[],
        sector_mods={},
        equity=1000.0,
        cash=1000.0,
        market="US",
    )
    assert winner is None
    assert "non-major exchange OTC" in reason

    # 2. TH illiquid stock (<15M THB ADTV) must be rejected
    th_illiquid = [
        {
            "symbol": "TINY.BK",
            "price": 10.0,
            "stop": 9.5,
            "target": 11.0,
            "sector": "Finance",
            "score": 85.0,
            "source": "Thai Swing (DIP_BUY)",
            "avg_volume": 100_000,  # 1M THB ADTV < 15M THB
        }
    ]
    winner_th, reason_th = jt.evaluate_and_select_trade(
        candidates=th_illiquid,
        open_positions=[],
        sector_mods={},
        equity=30000.0,
        cash=30000.0,
        market="TH",
    )
    assert winner_th is None
    assert "ADTV" in reason_th

    # 3. TH Momentum stop clamped to >= 5.0% and target capped to ~1.8R (not 2.5R)
    th_mom = [
        {
            "symbol": "PTT.BK",
            "price": 40.0,
            "stop": 38.75,  # only 3.1% -> clamped to >= 5% (38.0)
            "target": 48.0,
            "sector": "Energy Minerals",
            "score": 86.0,
            "source": "Thai Swing (MOMENTUM)",
            "rsi": 58.0,
            "volume": 2_000_000,
            "avg_volume": 1_000_000,
        }
    ]
    with patch(
        "scripts.decision_engine.evaluate_signal",
        return_value={"decision": "open", "components": {"decision_score": 90.0}},
    ):
        winner_mom, _ = jt.evaluate_and_select_trade(
            candidates=th_mom,
            open_positions=[],
            sector_mods={},
            equity=30000.0,
            cash=30000.0,
            market="TH",
        )
    assert winner_mom is not None
    assert winner_mom["stop_price"] <= 38.0
    assert winner_mom["rr_ratio"] <= 1.85

    # 4. US Swing stop clamped to >= 5.5% on valid NASDAQ stock
    us_valid = [
        {
            "symbol": "AAPL",
            "board": "NASDAQ",
            "price": 100.0,
            "stop": 96.0,  # 4.0% -> clamped to 5.5% (94.5)
            "target": 115.0,
            "sector": "Electronic Technology",
            "score": 88.0,
            "source": "US Pullback (DIP_BUY)",
            "rsi": 50.0,
        }
    ]
    with patch(
        "scripts.decision_engine.evaluate_signal",
        return_value={"decision": "open", "components": {"decision_score": 90.0}},
    ):
        winner_us, _ = jt.evaluate_and_select_trade(
            candidates=us_valid,
            open_positions=[],
            sector_mods={},
            equity=1000.0,
            cash=1000.0,
            market="US",
        )
    assert winner_us is not None
    assert winner_us["stop_price"] <= 94.50
