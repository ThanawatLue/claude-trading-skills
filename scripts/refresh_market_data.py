#!/usr/bin/env python3
"""Refresh local SQLite market data for TH & US signal calibration and gating.

Provides idempotent CLI maintenance without enabling live trading:
- init-nvdr: Ensure `nvdr_flow` table exists in `state/market_cache.db`.
- bars: Batch refresh daily OHLCV bars from yfinance for ledger signals,
  open paper positions, and TH/US benchmarks (`^SET.BK`, `TDEX.BK`, `SPY`, `^GSPC`).
- earnings: Refresh `earnings_scan` dates via yfinance calendar (best effort).
- all: Run init-nvdr -> bars -> backfill-risk -> update-outcomes -> earnings.

Usage:
    python scripts/refresh_market_data.py all --start 2025-04-01 --max-earnings 30
    python scripts/refresh_market_data.py bars --market US --start 2025-04-01
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import nvdr_flow_filter, signal_ledger  # noqa: E402
from scripts.cache_manager import CacheManager  # noqa: E402

DEFAULT_DB_PATH = PROJECT_ROOT / "state" / "market_cache.db"
BENCHMARKS_BY_MARKET: dict[str, tuple[str, ...]] = {
    "TH": ("^SET.BK", "TDEX.BK"),
    "US": ("SPY", "^GSPC"),
}
ETF_SKIP_EARNINGS = frozenset({"SPY", "QQQ", "IWM", "DIA", "TDEX.BK"})


def _to_yf_symbol(symbol: str) -> str:
    sym = symbol.upper().strip()
    if sym.startswith("^") or sym.endswith(".BK"):
        return sym
    if "." in sym:
        return sym.replace(".", "-")
    return sym


def collect_target_symbols(
    conn: sqlite3.Connection,
    *,
    market: str | None = None,
    extra_symbols: Sequence[str] | None = None,
) -> list[str]:
    """Collect distinct symbols from signal_ledger, open paper_trade, and benchmarks."""
    mkt = market.upper() if market else None
    symbols: set[str] = set()

    if mkt in BENCHMARKS_BY_MARKET:
        symbols.update(BENCHMARKS_BY_MARKET[mkt])
    elif mkt is None:
        for bms in BENCHMARKS_BY_MARKET.values():
            symbols.update(bms)

    for table, where_extra in (
        ("signal_ledger", ""),
        ("paper_trade", "status = 'open'"),
    ):
        try:
            clauses: list[str] = []
            params: list[Any] = []
            if where_extra:
                clauses.append(where_extra)
            if mkt:
                clauses.append("UPPER(market) = ?")
                params.append(mkt)
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"SELECT DISTINCT symbol FROM {table} {where_sql}",
                params,
            ).fetchall()
            for row in rows:
                if row[0]:
                    symbols.add(str(row[0]).upper().strip())
        except sqlite3.OperationalError:
            continue

    for sym in extra_symbols or ():
        clean = str(sym).upper().strip()
        if clean:
            symbols.add(clean)

    return sorted(symbols)


def _df_to_bars(df: Any) -> list[dict[str, Any]]:
    bars: list[dict[str, Any]] = []
    if df is None or getattr(df, "empty", True):
        return bars
    for dt, row in df.iterrows():
        close = row.get("Close")
        try:
            close_f = float(close)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(close_f) or close_f <= 0:
            continue

        def _num(cur_row: Any, col: str, fallback: float) -> float:
            val = cur_row.get(col)
            try:
                f = float(val)
                return f if math.isfinite(f) and f > 0 else fallback
            except (TypeError, ValueError):
                return fallback

        vol_raw = row.get("Volume")
        try:
            vol_f = float(vol_raw)
            vol = int(vol_f) if math.isfinite(vol_f) and vol_f >= 0 else 0
        except (TypeError, ValueError):
            vol = 0

        date_str = str(dt)[:10]
        bars.append(
            {
                "date": date_str,
                "open": _num(row, "Open", close_f),
                "high": _num(row, "High", close_f),
                "low": _num(row, "Low", close_f),
                "close": close_f,
                "volume": vol,
            }
        )
    return bars


def _default_downloader(tickers: list[str], start: str, **kwargs: Any) -> Any:
    import yfinance as yf

    return yf.download(
        tickers,
        start=start,
        interval="1d",
        auto_adjust=True,
        group_by="ticker",
        progress=False,
        threads=True,
        **kwargs,
    )


def refresh_price_bars(
    db_path: Path | str,
    symbols: Sequence[str],
    *,
    start_date: str = "2025-04-01",
    chunk_size: int = 25,
    downloader: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Batch-download OHLCV bars and upsert valid rows into SQLite price_bar."""
    clean_symbols = [str(s).upper().strip() for s in symbols if str(s).strip()]
    if not clean_symbols:
        return {"requested": 0, "updated_symbols": 0, "bars_written": 0, "failed_symbols": []}

    dl = downloader or _default_downloader
    cache = CacheManager(db_path)
    updated_symbols = 0
    bars_written = 0
    failed_symbols: list[str] = []

    for i in range(0, len(clean_symbols), max(1, chunk_size)):
        chunk = clean_symbols[i : i + max(1, chunk_size)]
        yf_map = {sym: _to_yf_symbol(sym) for sym in chunk}
        yf_tickers = list(dict.fromkeys(yf_map.values()))
        try:
            df = dl(yf_tickers, start=start_date)
        except Exception:
            failed_symbols.extend(chunk)
            continue

        if df is None or getattr(df, "empty", True):
            failed_symbols.extend(chunk)
            continue

        is_multi = hasattr(df.columns, "nlevels") and df.columns.nlevels > 1
        top_levels = set(df.columns.get_level_values(0)) if is_multi else set()

        for orig_sym, yf_sym in yf_map.items():
            sub_df = None
            try:
                if is_multi:
                    if yf_sym in top_levels:
                        sub_df = df[yf_sym]
                    elif orig_sym in top_levels:
                        sub_df = df[orig_sym]
                elif len(yf_tickers) == 1:
                    sub_df = df
            except Exception:
                sub_df = None

            bars = _df_to_bars(sub_df)
            if not bars:
                failed_symbols.append(orig_sym)
                continue
            cache.upsert_bars(orig_sym, bars)
            updated_symbols += 1
            bars_written += len(bars)

    return {
        "requested": len(clean_symbols),
        "updated_symbols": updated_symbols,
        "bars_written": bars_written,
        "failed_symbols": failed_symbols,
    }


def _default_earnings_fetcher(symbol: str) -> str | None:
    import pandas as pd
    import yfinance as yf

    ticker = yf.Ticker(_to_yf_symbol(symbol))
    cal = ticker.calendar
    if cal is None:
        return None
    date_val = None
    if isinstance(cal, dict):
        dates = cal.get("Earnings Date")
        if dates:
            date_val = dates[0] if isinstance(dates, (list, tuple)) else dates
    elif hasattr(cal, "empty") and not cal.empty and "Earnings Date" in cal:
        dates = cal["Earnings Date"]
        if hasattr(dates, "iloc") and not dates.empty:
            date_val = dates.iloc[0]
    if date_val is None:
        return None
    return str(pd.to_datetime(date_val))[:10]


def refresh_earnings_cache(
    db_path: Path | str,
    symbols: Sequence[str],
    *,
    max_symbols: int = 40,
    fetcher: Callable[[str], str | None] | None = None,
) -> dict[str, Any]:
    """Refresh earnings_scan table for up to max_symbols non-benchmark tickers."""
    cache = CacheManager(db_path)
    fetch_fn = fetcher or _default_earnings_fetcher
    candidates = [
        str(s).upper().strip()
        for s in symbols
        if str(s).strip()
        and not str(s).strip().startswith("^")
        and str(s).upper().strip() not in ETF_SKIP_EARNINGS
    ][: max(0, max_symbols)]

    now_str = datetime.now(timezone.utc).isoformat()
    checked = 0
    with_date = 0
    failed = 0

    with cache._conn() as conn:
        for sym in candidates:
            try:
                found_date = fetch_fn(sym)
                if found_date:
                    found_date = str(found_date)[:10]
                    with_date += 1
                conn.execute(
                    """INSERT OR REPLACE INTO earnings_scan
                       (symbol, checked_at, found_date, timing)
                       VALUES (?, ?, ?, ?)""",
                    (sym, now_str, found_date, None),
                )
                checked += 1
            except Exception:
                failed += 1
        conn.commit()

    return {"checked": checked, "with_date": with_date, "failed": failed}


def ensure_nvdr_table(db_path: Path | str) -> bool:
    """Create nvdr_flow SQLite table if missing."""
    nvdr_flow_filter.init_nvdr_table(Path(db_path))
    return True


def run_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Refresh local SQLite market cache")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_nvdr = sub.add_parser("init-nvdr")
    p_nvdr.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)

    p_bars = sub.add_parser("bars")
    p_bars.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    p_bars.add_argument("--market", choices=["TH", "US"])
    p_bars.add_argument("--start", default="2025-04-01")
    p_bars.add_argument("--chunk-size", type=int, default=25)
    p_bars.add_argument("--extra", default="")

    p_earn = sub.add_parser("earnings")
    p_earn.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    p_earn.add_argument("--market", choices=["TH", "US"])
    p_earn.add_argument("--max-symbols", type=int, default=40)

    p_fund = sub.add_parser("fundamentals")
    p_fund.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    p_fund.add_argument("--market", choices=["TH", "US"])
    p_fund.add_argument("--max-symbols", type=int, default=30)

    p_imp = sub.add_parser("import-nvdr")
    p_imp.add_argument("file", type=Path)
    p_imp.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    p_imp.add_argument("--date", default=None)

    p_all = sub.add_parser("all")
    p_all.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    p_all.add_argument("--market", choices=["TH", "US"])
    p_all.add_argument("--start", default="2025-04-01")
    p_all.add_argument("--chunk-size", type=int, default=25)
    p_all.add_argument("--max-earnings", type=int, default=30)
    p_all.add_argument("--max-fundamentals", type=int, default=25)

    args = parser.parse_args(argv)
    db_path = Path(args.db_path)

    if args.cmd == "init-nvdr":
        ensure_nvdr_table(db_path)
        print(json.dumps({"db_path": str(db_path), "nvdr_table": "ready"}, indent=2))
        return 0

    if args.cmd == "import-nvdr":
        res = nvdr_flow_filter.import_nvdr_file(args.file, trade_date=args.date, db_path=db_path)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    with signal_ledger.connect(db_path) as conn:
        extra = [x for x in getattr(args, "extra", "").split(",") if x.strip()]
        symbols = collect_target_symbols(conn, market=args.market, extra_symbols=extra)

    if args.cmd == "bars":
        result = refresh_price_bars(
            db_path, symbols, start_date=args.start, chunk_size=args.chunk_size
        )
    elif args.cmd == "earnings":
        result = refresh_earnings_cache(db_path, symbols, max_symbols=args.max_symbols)
    elif args.cmd == "fundamentals":
        from scripts import free_fundamentals

        result = free_fundamentals.refresh_fundamentals(
            db_path, symbols, market=args.market, max_symbols=args.max_symbols
        )
    else:
        from scripts import free_fundamentals

        ensure_nvdr_table(db_path)
        bars_res = refresh_price_bars(
            db_path, symbols, start_date=args.start, chunk_size=args.chunk_size
        )
        with signal_ledger.connect(db_path) as conn:
            risk_res = signal_ledger.backfill_missing_risk_levels(conn, market=args.market)
            out_res = signal_ledger.update_outcomes(conn, market=args.market)
        earn_res = refresh_earnings_cache(db_path, symbols, max_symbols=args.max_earnings)
        fund_res = free_fundamentals.refresh_fundamentals(
            db_path, symbols, market=args.market, max_symbols=args.max_fundamentals
        )
        result = {
            "nvdr_table": "ready",
            "bars": bars_res,
            "backfill_risk": risk_res,
            "update_outcomes": out_res,
            "earnings": earn_res,
            "fundamentals": fund_res,
        }

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
