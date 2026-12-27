"""Portfolio vs Benchmark (SET Index / S&P 500 SPY) Analytics Service.

Read-only analytics layer powering the Performance tab's Equity vs Benchmark
chart and Alpha metrics for both TH (^SET.BK) and US (SPY) markets.
"""

from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yfinance as yf

BENCHMARK_META = {
    "TH": {
        "symbol": "^SET.BK",
        "fallback_symbol": "TDEX.BK",
        "label": "SET Index",
        "currency": "฿",
        "initial_capital": 30_000.0,
    },
    "US": {
        "symbol": "SPY",
        "fallback_symbol": "^GSPC",
        "label": "S&P 500 (SPY)",
        "currency": "$",
        "initial_capital": 1_000.0,
    },
}

_BENCH_CACHE: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}
_CACHE_TTL_SECONDS = 1800  # 30 minutes


def _finite(value: Any) -> float | None:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _max_drawdown_from_returns(series: list[dict[str, Any]]) -> float:
    """Compute max peak-to-trough drawdown (%) from cumulative return % series."""
    if not series:
        return 0.0
    peak_eq = 100.0
    max_dd = 0.0
    for point in series:
        eq = 100.0 + float(point["value"])
        if eq > peak_eq:
            peak_eq = eq
        if peak_eq > 0:
            dd = ((eq - peak_eq) / peak_eq) * 100.0
            if dd < max_dd:
                max_dd = dd
    return round(max_dd, 2)


def _fetch_yfinance_closes(symbol: str, start_date: str) -> list[dict[str, Any]]:
    """Fetch daily closing prices from yfinance with 30-min in-memory cache."""
    key = (symbol, start_date)
    now = time.time()
    cached = _BENCH_CACHE.get(key)
    if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    try:
        hist = yf.Ticker(symbol).history(start=start_date, interval="1d", auto_adjust=True)
        if hist is None or hist.empty or "Close" not in hist.columns:
            return []
        out: list[dict[str, Any]] = []
        for idx, row in hist.iterrows():
            close_val = _finite(row["Close"])
            if close_val is None or close_val <= 0:
                continue
            dt_str = idx.strftime("%Y-%m-%d")
            out.append({"time": dt_str, "close": close_val})
        if out:
            _BENCH_CACHE[key] = (now, out)
        return out
    except Exception:
        return []


def _load_paper_trades(db_path: Path | str, market: str) -> list[dict[str, Any]]:
    path = Path(db_path)
    if not path.exists():
        return []
    with sqlite3.connect(str(path), timeout=30.0) as conn:
        conn.row_factory = sqlite3.Row
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "paper_trade" not in tables:
            return []
        cols = {r[1] for r in conn.execute("PRAGMA table_info(paper_trade)").fetchall()}

        opened_col = (
            "entry_at"
            if "entry_at" in cols
            else ("opened_at" if "opened_at" in cols else "created_at")
        )
        closed_col = (
            "exit_at"
            if "exit_at" in cols
            else ("closed_at" if "closed_at" in cols else "last_updated")
        )
        pnl_col = "realized_pnl" if "realized_pnl" in cols else ("pnl" if "pnl" in cols else "NULL")
        portfolio_sel = "portfolio" if "portfolio" in cols else "'quant'"
        r_sel = "realized_r" if "realized_r" in cols else "NULL"
        exit_sel = "exit_price" if "exit_price" in cols else "NULL"
        closed_sel = closed_col if closed_col in cols else "NULL"
        opened_sel = opened_col if opened_col in cols else "NULL"

        rows = conn.execute(
            f"""SELECT id, symbol, market, status, shares, entry_price,
                       {exit_sel} AS exit_price,
                       {pnl_col} AS pnl,
                       {r_sel} AS realized_r,
                       {opened_sel} AS opened_at,
                       {closed_sel} AS closed_at,
                       {portfolio_sel} AS portfolio
                FROM paper_trade
                WHERE UPPER(market) = ?
                ORDER BY COALESCE({closed_sel}, {opened_sel}) ASC, id ASC""",
            (market.upper(),),
        ).fetchall()
        return [dict(r) for r in rows]


def _trade_pnl(row: dict[str, Any]) -> float:
    pnl = _finite(row.get("pnl"))
    if pnl is not None:
        return pnl
    entry = _finite(row.get("entry_price"))
    exit_p = _finite(row.get("exit_price"))
    shares = _finite(row.get("shares")) or 0.0
    if entry is not None and exit_p is not None and shares > 0:
        return (exit_p - entry) * shares
    return 0.0


def _summarize_portfolio_slice(
    trades: list[dict[str, Any]], initial_capital: float
) -> dict[str, Any]:
    closed = [t for t in trades if str(t.get("status") or "").startswith("closed")]
    open_trades = [t for t in trades if str(t.get("status") or "") == "open"]
    rs = [r for t in closed if (r := _finite(t.get("realized_r"))) is not None]
    pnls = [_trade_pnl(t) for t in closed]
    wins = sum(
        1
        for t in closed
        if (
            (_finite(t.get("realized_r")) or 0.0) > 0
            if _finite(t.get("realized_r")) is not None
            else _trade_pnl(t) > 0
        )
    )
    losses = len(closed) - wins
    total_pnl = round(sum(pnls), 2)
    return_pct = round((total_pnl / initial_capital) * 100.0, 2) if initial_capital > 0 else 0.0
    return {
        "closed_trades": len(closed),
        "open_trades": len(open_trades),
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / len(closed), 4) if closed else None,
        "avg_r": round(sum(rs) / len(rs), 3) if rs else None,
        "total_pnl": total_pnl,
        "return_pct": return_pct,
    }


def _build_return_series(
    closed_trades: list[dict[str, Any]],
    timeline_dates: list[str],
    initial_capital: float,
) -> list[dict[str, Any]]:
    """Map cumulative realized PnL % onto a shared sorted trading-date timeline."""
    if not timeline_dates or initial_capital <= 0:
        return []
    pnl_by_date: dict[str, float] = {}
    for t in closed_trades:
        dt = str(t.get("closed_at") or t.get("opened_at") or "")[:10]
        if not dt:
            continue
        pnl_by_date[dt] = pnl_by_date.get(dt, 0.0) + _trade_pnl(t)

    # Fold any trades predating the first benchmark date into the starting point
    first_dt = timeline_dates[0]
    cum_pnl = sum(val for dt, val in pnl_by_date.items() if dt < first_dt)
    series: list[dict[str, Any]] = []
    remaining_events = sorted((dt, val) for dt, val in pnl_by_date.items() if dt >= first_dt)
    ev_idx = 0

    for dt in timeline_dates:
        while ev_idx < len(remaining_events) and remaining_events[ev_idx][0] <= dt:
            cum_pnl += remaining_events[ev_idx][1]
            ev_idx += 1
        series.append({"time": dt, "value": round((cum_pnl / initial_capital) * 100.0, 2)})

    return series


def build_benchmark_analytics(
    db_path: Path | str,
    market: str = "TH",
    *,
    fetcher: Callable[[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Build Portfolio vs Benchmark (SET / SPY) equity comparison and Alpha KPIs."""
    mkt = "TH" if str(market).upper() == "TH" else "US"
    meta = BENCHMARK_META[mkt]
    initial_cap = float(meta["initial_capital"])

    trades = _load_paper_trades(db_path, mkt)
    closed = [t for t in trades if str(t.get("status") or "").startswith("closed")]
    quant_trades = [t for t in trades if str(t.get("portfolio") or "quant").lower() != "jules"]
    jules_trades = [t for t in trades if str(t.get("portfolio") or "").lower() == "jules"]

    # Choose start date: earliest trade date minus 3 days, or 90 days ago if empty
    trade_dates = sorted(
        dt
        for t in trades
        for raw in (t.get("opened_at"), t.get("closed_at"))
        if raw and len(dt := str(raw)[:10]) == 10
    )
    if trade_dates:
        try:
            start_dt = (datetime.strptime(trade_dates[0], "%Y-%m-%d") - timedelta(days=3)).strftime(
                "%Y-%m-%d"
            )
        except ValueError:
            start_dt = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")
    else:
        start_dt = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")

    fetch_fn = fetcher or _fetch_yfinance_closes
    bench_symbol = meta["symbol"]
    bench_label = meta["label"]
    bench_bars = fetch_fn(bench_symbol, start_dt)
    if len(bench_bars) < 5 and meta.get("fallback_symbol"):
        fb_bars = fetch_fn(meta["fallback_symbol"], start_dt)
        if len(fb_bars) > len(bench_bars):
            bench_symbol = meta["fallback_symbol"]
            bench_bars = fb_bars
            if bench_symbol == "TDEX.BK":
                bench_label = "SET50 ETF (TDEX.BK)"

    if bench_bars:
        base_close = bench_bars[0]["close"]
        timeline_dates = [b["time"] for b in bench_bars]
        benchmark_series = [
            {"time": b["time"], "value": round(((b["close"] / base_close) - 1.0) * 100.0, 2)}
            for b in bench_bars
        ]
    else:
        # Graceful offline fallback: build timeline directly from trade dates
        timeline_dates = sorted(set(trade_dates)) or [datetime.now().strftime("%Y-%m-%d")]
        benchmark_series = []

    portfolio_series = _build_return_series(closed, timeline_dates, initial_cap)
    quant_closed = [t for t in quant_trades if str(t.get("status") or "").startswith("closed")]
    jules_closed = [t for t in jules_trades if str(t.get("status") or "").startswith("closed")]
    quant_series = _build_return_series(quant_closed, timeline_dates, initial_cap)
    jules_series = _build_return_series(jules_closed, timeline_dates, initial_cap)

    port_ret = portfolio_series[-1]["value"] if portfolio_series else 0.0
    bench_ret = benchmark_series[-1]["value"] if benchmark_series else None
    alpha_pct = round(port_ret - bench_ret, 2) if bench_ret is not None else None

    return {
        "as_of": datetime.now().isoformat(timespec="seconds"),
        "market": mkt,
        "currency": meta["currency"],
        "initial_capital": initial_cap,
        "benchmark_symbol": bench_symbol,
        "benchmark_label": bench_label,
        "start_date": timeline_dates[0] if timeline_dates else start_dt,
        "end_date": timeline_dates[-1] if timeline_dates else start_dt,
        "summary": {
            "portfolio_return_pct": port_ret,
            "benchmark_return_pct": bench_ret,
            "alpha_pct": alpha_pct,
            "portfolio_max_dd_pct": _max_drawdown_from_returns(portfolio_series),
            "benchmark_max_dd_pct": _max_drawdown_from_returns(benchmark_series)
            if benchmark_series
            else None,
            "closed_trades": len(closed),
            "open_trades": len(trades) - len(closed),
        },
        "portfolios": {
            "quant": _summarize_portfolio_slice(quant_trades, initial_cap),
            "jules": _summarize_portfolio_slice(jules_trades, initial_cap),
        },
        "series": {
            "portfolio": portfolio_series,
            "benchmark": benchmark_series,
            "quant": quant_series,
            "jules": jules_series,
        },
    }
