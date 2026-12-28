"""Unit tests for scripts/refresh_market_data.py (100% offline)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from scripts import refresh_market_data as rmd


def test_collect_target_symbols_gathers_ledger_open_trades_and_benchmarks(tmp_path: Path) -> None:
    db_path = tmp_path / "market_cache.db"
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("CREATE TABLE signal_ledger (symbol TEXT, market TEXT)")
        conn.execute("CREATE TABLE paper_trade (symbol TEXT, market TEXT, status TEXT)")
        conn.executemany(
            "INSERT INTO signal_ledger VALUES (?, ?)",
            [("advanc.bk", "TH"), ("PTT.BK", "TH"), ("NVDA", "US")],
        )
        conn.executemany(
            "INSERT INTO paper_trade VALUES (?, ?, ?)",
            [("TIDLOR.BK", "TH", "open"), ("MSFT", "US", "closed_stop"), ("AAPL", "US", "open")],
        )
        conn.commit()

        all_syms = rmd.collect_target_symbols(conn, extra_symbols=["msft", "PTT.BK"])
        th_syms = rmd.collect_target_symbols(conn, market="TH")
        us_syms = rmd.collect_target_symbols(conn, market="US")

    assert {"ADVANC.BK", "PTT.BK", "NVDA", "TIDLOR.BK", "AAPL", "MSFT"}.issubset(all_syms)
    assert {"^SET.BK", "TDEX.BK", "SPY", "^GSPC"}.issubset(all_syms)
    assert {"ADVANC.BK", "PTT.BK", "TIDLOR.BK", "^SET.BK", "TDEX.BK"}.issubset(th_syms)
    assert "NVDA" not in th_syms
    assert {"NVDA", "AAPL", "SPY", "^GSPC"}.issubset(us_syms)
    assert "ADVANC.BK" not in us_syms


def test_refresh_price_bars_handles_single_and_multiindex_and_drops_nan(tmp_path: Path) -> None:
    db_path = tmp_path / "market_cache.db"

    def fake_downloader(tickers, start, **kwargs):
        idx = pd.to_datetime(["2026-12-22", "2026-12-23", "2026-12-24"])
        if len(tickers) == 1:
            return pd.DataFrame(
                {
                    "Open": [100.0, 101.0, float("nan")],
                    "High": [102.0, 103.0, float("nan")],
                    "Low": [99.0, 100.0, float("nan")],
                    "Close": [101.0, 102.5, float("nan")],
                    "Volume": [1000.0, 1200.0, 0.0],
                },
                index=idx,
            )
        cols = pd.MultiIndex.from_product(
            [["AAPL", "BAD"], ["Open", "High", "Low", "Close", "Volume"]]
        )
        df = pd.DataFrame(index=idx, columns=cols, dtype=float)
        df[("AAPL", "Open")] = [180.0, 181.0, 182.0]
        df[("AAPL", "High")] = [182.0, 183.0, 184.0]
        df[("AAPL", "Low")] = [179.0, 180.0, 181.0]
        df[("AAPL", "Close")] = [181.0, 182.0, 0.0]  # 0.0 must be dropped
        df[("AAPL", "Volume")] = [5000.0, 6000.0, 0.0]
        return df

    single = rmd.refresh_price_bars(
        db_path, ["SPY"], start_date="2026-12-01", chunk_size=25, downloader=fake_downloader
    )
    assert single == {
        "requested": 1,
        "updated_symbols": 1,
        "bars_written": 2,
        "failed_symbols": [],
    }

    multi = rmd.refresh_price_bars(
        db_path,
        ["AAPL", "BAD"],
        start_date="2026-12-01",
        chunk_size=25,
        downloader=fake_downloader,
    )
    assert multi["requested"] == 2
    assert multi["updated_symbols"] == 1
    assert multi["bars_written"] == 2
    assert multi["failed_symbols"] == ["BAD"]


def test_refresh_earnings_cache_skips_benchmarks_and_persists(tmp_path: Path) -> None:
    db_path = tmp_path / "market_cache.db"

    def fake_fetcher(sym: str) -> str | None:
        return {"NVDA": "2027-02-20", "PTT.BK": None}.get(sym)

    res = rmd.refresh_earnings_cache(
        db_path,
        ["^SET.BK", "TDEX.BK", "SPY", "^GSPC", "NVDA", "PTT.BK"],
        max_symbols=10,
        fetcher=fake_fetcher,
    )
    assert res["checked"] == 2
    assert res["with_date"] == 1
    assert res["failed"] == 0

    with sqlite3.connect(str(db_path)) as conn:
        rows = dict(conn.execute("SELECT symbol, found_date FROM earnings_scan").fetchall())
    assert rows == {"NVDA": "2027-02-20", "PTT.BK": None}


def test_ensure_nvdr_table_creates_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "market_cache.db"
    assert rmd.ensure_nvdr_table(db_path) is True
    with sqlite3.connect(str(db_path)) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert "nvdr_flow" in tables


def test_cli_import_nvdr_subcommand(tmp_path: Path, capsys) -> None:
    db_path = tmp_path / "market_cache.db"
    csv_file = tmp_path / "nvdr_2026-12-25.csv"
    csv_file.write_text(
        "Symbol,Buy Value (MB),Sell Value (MB),Net Value (MB),NVDR %\nPTT,25.0,5.0,20.0,18.0\n",
        encoding="utf-8",
    )
    rc = rmd.run_cli(["import-nvdr", str(csv_file), "--db-path", str(db_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert '"inserted": 1' in out
