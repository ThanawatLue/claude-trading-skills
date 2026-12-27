"""Unit tests for dashboard/services/benchmark_service.py and analytics endpoints."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dashboard import app as dashboard_app  # noqa: E402
from dashboard.services.benchmark_service import build_benchmark_analytics  # noqa: E402


def _seed_paper_db(db_path: Path) -> None:
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """CREATE TABLE paper_trade (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                market TEXT,
                status TEXT,
                shares REAL,
                entry_price REAL,
                exit_price REAL,
                pnl REAL,
                realized_r REAL,
                opened_at TEXT,
                closed_at TEXT,
                portfolio TEXT
            )"""
        )
        rows = [
            (
                "RJH.BK",
                "TH",
                "closed_target",
                400,
                17.90,
                18.70,
                320.0,
                1.20,
                "2026-12-01T03:30:00",
                "2026-12-05T09:00:00",
                "quant",
            ),
            (
                "RCL.BK",
                "TH",
                "closed_stop",
                100,
                46.50,
                44.75,
                -175.0,
                -1.11,
                "2026-12-03T03:30:00",
                "2026-12-08T09:00:00",
                "jules",
            ),
            (
                "NVDA",
                "US",
                "closed_target",
                2,
                120.0,
                135.0,
                30.0,
                1.80,
                "2026-12-02T14:30:00",
                "2026-12-09T20:00:00",
                "quant",
            ),
        ]
        conn.executemany(
            """INSERT INTO paper_trade
               (symbol, market, status, shares, entry_price, exit_price, pnl, realized_r, opened_at, closed_at, portfolio)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        conn.commit()


def test_build_benchmark_analytics_th_and_us(tmp_path: Path):
    db_path = tmp_path / "market_cache.db"
    _seed_paper_db(db_path)

    def fake_fetcher(symbol: str, start_date: str):
        if symbol == "^SET.BK":
            return [
                {"time": "2026-12-01", "close": 1400.0},
                {"time": "2026-12-05", "close": 1386.0},  # -1.0%
                {"time": "2026-12-08", "close": 1372.0},  # -2.0%
            ]
        if symbol == "SPY":
            return [
                {"time": "2026-12-02", "close": 500.0},
                {"time": "2026-12-09", "close": 510.0},  # +2.0%
            ]
        return []

    th = build_benchmark_analytics(db_path, market="TH", fetcher=fake_fetcher)
    assert th["market"] == "TH"
    assert th["benchmark_symbol"] == "^SET.BK"
    assert th["currency"] == "฿"
    # Net TH PnL = +320 - 175 = +145 / 30,000 = +0.48%
    assert th["summary"]["portfolio_return_pct"] == 0.48
    assert th["summary"]["benchmark_return_pct"] == -2.0
    assert th["summary"]["alpha_pct"] == 2.48
    assert th["portfolios"]["quant"]["wins"] == 1
    assert th["portfolios"]["jules"]["losses"] == 1
    assert len(th["series"]["portfolio"]) == 3
    assert len(th["series"]["benchmark"]) == 3

    us = build_benchmark_analytics(db_path, market="US", fetcher=fake_fetcher)
    assert us["market"] == "US"
    assert us["benchmark_symbol"] == "SPY"
    assert us["summary"]["portfolio_return_pct"] == 3.0
    assert us["summary"]["benchmark_return_pct"] == 2.0
    assert us["summary"]["alpha_pct"] == 1.0


def test_analytics_benchmark_and_replay_routes(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "market_cache.db"
    _seed_paper_db(db_path)
    monkeypatch.setattr(dashboard_app, "DB_PATH", str(db_path))
    monkeypatch.setattr(
        "dashboard.services.benchmark_service._fetch_yfinance_closes",
        lambda sym, start: [
            {"time": "2026-12-01", "close": 1400.0},
            {"time": "2026-12-08", "close": 1414.0},
        ],
    )

    client = dashboard_app.app.test_client()
    r1 = client.get("/api/analytics/benchmark?market=TH")
    assert r1.status_code == 200
    d1 = r1.get_json()
    assert d1["benchmark_symbol"] == "^SET.BK"
    assert d1["summary"]["closed_trades"] == 2

    r2 = client.get("/api/analytics/replay?market=TH&horizon=20")
    assert r2.status_code == 200
    d2 = r2.get_json()
    assert d2["market"] == "TH"
    assert d2["horizon_days"] == 20
    assert isinstance(d2["profiles"], list)


def test_benchmark_works_with_production_paper_trade_schema(tmp_path: Path):
    """Ensure SQL matches real paper_trade schema (entry_at, exit_at, realized_pnl)."""
    db_path = tmp_path / "prod_schema.db"
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """CREATE TABLE paper_trade (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                market TEXT NOT NULL,
                status TEXT NOT NULL,
                entry_price REAL NOT NULL,
                entry_at TEXT NOT NULL,
                shares INTEGER NOT NULL,
                stop_price REAL NOT NULL,
                target_price REAL NOT NULL,
                initial_risk REAL NOT NULL,
                exit_price REAL,
                exit_at TEXT,
                realized_pnl REAL,
                realized_r REAL,
                portfolio TEXT NOT NULL DEFAULT 'quant'
            )"""
        )
        conn.execute(
            """INSERT INTO paper_trade
               (symbol, market, status, entry_price, entry_at, shares, stop_price, target_price, initial_risk,
                exit_price, exit_at, realized_pnl, realized_r, portfolio)
               VALUES ('RJH.BK','TH','closed_target',17.9,'2026-12-01T03:00:00',400,17.3,18.7,240.0,
                       18.7,'2026-12-05T09:00:00',300.0,1.20,'quant')"""
        )
        conn.commit()

    res = build_benchmark_analytics(
        db_path,
        market="TH",
        fetcher=lambda sym, start: (
            [{"time": "2026-12-05", "close": 1400.0}]
            if sym == "^SET.BK"
            else [
                {"time": "2026-12-01", "close": 10.0},
                {"time": "2026-12-02", "close": 10.0},
                {"time": "2026-12-03", "close": 10.0},
                {"time": "2026-12-04", "close": 10.0},
                {"time": "2026-12-05", "close": 10.0},
            ]
        ),
    )
    assert res["benchmark_symbol"] == "TDEX.BK"
    assert res["benchmark_label"] == "SET50 ETF (TDEX.BK)"
    assert res["summary"]["closed_trades"] == 1
    assert res["summary"]["portfolio_return_pct"] == 1.0
    assert res["summary"]["alpha_pct"] == 1.0
