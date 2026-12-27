#!/usr/bin/env python3
"""Read-only Signal Ledger Replay Backtest Engine (TH & US).

Simulates historical strategy rules directly over completed rows in
`signal_ledger` + `signal_outcome` without mutating any live state.

Usage:
    python scripts/replay_signal_backtest.py --market TH --horizon 20 --compare
    python scripts/replay_signal_backtest.py --market US --horizon 20 --min-score 75
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_DB_PATH = PROJECT_ROOT / "state" / "market_cache.db"

# Default round-trip transaction costs (bps):
# - TH (InnovestX): (0.15% + 0.005% + 0.001%) * 1.07 * 2 + 10 bps round-trip slippage ~= 43.4 bps
# - US (zero-commission + slippage): 10 bps round-trip
DEFAULT_ROUND_TRIP_COST_BPS = {
    "TH": 43.4,
    "US": 10.0,
}


def _finite(value: Any) -> float | None:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _normalize_return_decimal(value: Any) -> float | None:
    num = _finite(value)
    if num is None:
        return None
    # Ledger return_pct is stored as a decimal (e.g. 0.05 == +5%), while some
    # legacy rows may store percentage points. Keep small values as decimals.
    if abs(num) > 2.0:
        return num / 100.0
    return num


def _load_completed_outcomes(
    db_path: Path | str,
    market: str,
    horizon: int,
) -> list[dict[str, Any]]:
    path = Path(db_path)
    if not path.exists():
        return []
    with sqlite3.connect(str(path), timeout=30.0) as conn:
        conn.row_factory = sqlite3.Row
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "signal_ledger" not in tables or "signal_outcome" not in tables:
            return []
        rows = conn.execute(
            """SELECT s.signal_id, s.symbol, s.market, s.source_skill,
                      s.signal_date, s.raw_score, s.entry_price, s.stop_price,
                      s.target_price, o.horizon_days, o.evaluation_date,
                      o.return_pct, o.mae_pct, o.mfe_pct,
                      o.hit_stop, o.hit_target, o.theoretical_r
               FROM signal_ledger s
               JOIN signal_outcome o ON o.signal_id = s.signal_id
               WHERE UPPER(s.market) = ? AND o.horizon_days = ? AND o.is_complete = 1
               ORDER BY s.signal_date ASC, o.evaluation_date ASC, s.signal_id ASC""",
            (market.upper(), int(horizon)),
        ).fetchall()
        return [dict(r) for r in rows]


def _simulate_trade_r(
    row: dict[str, Any],
    *,
    stop_pct_fallback: float,
    target_r_cap: float | None,
    stop_r_floor: float,
    cost_bps: float,
) -> tuple[float | None, str]:
    """Compute realistic net R-multiple for one completed ledger signal."""
    entry = _finite(row.get("entry_price"))
    stop = _finite(row.get("stop_price"))
    if entry and stop and entry > stop > 0:
        risk_pct = (entry - stop) / entry
    else:
        risk_pct = max(stop_pct_fallback / 100.0, 0.01)

    mae = _normalize_return_decimal(row.get("mae_pct"))
    mfe = _normalize_return_decimal(row.get("mfe_pct"))
    ret = _normalize_return_decimal(row.get("return_pct"))
    theo_r = _finite(row.get("theoretical_r"))

    gross_r: float | None = None
    exit_type = "horizon"

    # Check stop-out first (conservative path-order when both MAE & MFE breach)
    if row.get("hit_stop") or (
        mae is not None and risk_pct > 0 and (mae / risk_pct) <= stop_r_floor
    ):
        gross_r = stop_r_floor
        exit_type = "stop"
    elif (
        target_r_cap is not None
        and mfe is not None
        and risk_pct > 0
        and (mfe / risk_pct) >= target_r_cap
    ):
        gross_r = target_r_cap
        exit_type = "target"
    elif row.get("hit_target") and target_r_cap is not None:
        gross_r = target_r_cap
        exit_type = "target"
    elif theo_r is not None:
        gross_r = theo_r
        if target_r_cap is not None and gross_r > target_r_cap:
            gross_r = target_r_cap
            exit_type = "target"
        elif gross_r < stop_r_floor:
            gross_r = stop_r_floor
            exit_type = "stop"
    elif ret is not None and risk_pct > 0:
        gross_r = ret / risk_pct
        if target_r_cap is not None and gross_r > target_r_cap:
            gross_r = target_r_cap
            exit_type = "target"
        elif gross_r < stop_r_floor:
            gross_r = stop_r_floor
            exit_type = "stop"

    if gross_r is None:
        return None, "missing"

    cost_r = (cost_bps / 10_000.0) / max(risk_pct, 0.005)
    return round(gross_r - cost_r, 4), exit_type


def _summarize_r_series(
    trades: list[dict[str, Any]],
    *,
    risk_per_trade_pct: float,
) -> dict[str, Any]:
    rs = [t["net_r"] for t in trades]
    n = len(rs)
    if n == 0:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": None,
            "expectancy_r": None,
            "profit_factor": None,
            "avg_win_r": None,
            "avg_loss_r": None,
            "total_r": 0.0,
            "compounded_return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "equity_curve": [],
        }

    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))

    equity = 100.0
    peak = 100.0
    max_dd_pct = 0.0
    by_date_equity: dict[str, float] = {}
    risk_frac = max(0.001, min(0.05, risk_per_trade_pct / 100.0))

    for t in trades:
        equity = max(1.0, equity * (1.0 + t["net_r"] * risk_frac))
        peak = max(peak, equity)
        dd_pct = ((equity - peak) / peak) * 100.0
        max_dd_pct = min(max_dd_pct, dd_pct)
        dt = str(t.get("evaluation_date") or t.get("signal_date") or "")[:10]
        if dt:
            by_date_equity[dt] = round(equity - 100.0, 2)

    curve = [{"time": k, "value": v} for k, v in sorted(by_date_equity.items())]
    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / n, 4),
        "expectancy_r": round(sum(rs) / n, 4),
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss > 0 else None,
        "avg_win_r": round(sum(wins) / len(wins), 3) if wins else None,
        "avg_loss_r": round(sum(losses) / len(losses), 3) if losses else None,
        "total_r": round(sum(rs), 2),
        "compounded_return_pct": round(equity - 100.0, 2),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "equity_curve": curve,
    }


def run_signal_replay(
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    market: str = "TH",
    horizon: int = 20,
    min_score: float = 70.0,
    sources: list[str] | None = None,
    risk_per_trade_pct: float = 1.0,
    stop_pct_fallback: float = 5.0,
    target_r_cap: float | None = None,
    stop_r_floor: float = -1.0,
    transaction_cost_bps: float | None = None,
) -> dict[str, Any]:
    """Run deterministic replay simulation on completed Signal Ledger outcomes."""
    mkt = market.upper()
    cost_bps = (
        float(transaction_cost_bps)
        if transaction_cost_bps is not None
        else DEFAULT_ROUND_TRIP_COST_BPS.get(mkt, 15.0)
    )
    allowed_sources = {s.strip().lower() for s in sources} if sources else None

    rows = _load_completed_outcomes(db_path, mkt, horizon)
    seen_keys: set[tuple[str, str, str]] = set()
    simulated: list[dict[str, Any]] = []

    for row in rows:
        src = str(row.get("source_skill") or "unknown").strip()
        if allowed_sources is not None and src.lower() not in allowed_sources:
            continue

        raw_score = _finite(row.get("raw_score"))
        if raw_score is not None and raw_score < min_score:
            continue

        sym = str(row.get("symbol") or "").upper()
        sig_date = str(row.get("signal_date") or "")[:10]
        dedupe_key = (sym, sig_date, src.lower())
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)

        net_r, exit_type = _simulate_trade_r(
            row,
            stop_pct_fallback=stop_pct_fallback,
            target_r_cap=target_r_cap,
            stop_r_floor=stop_r_floor,
            cost_bps=cost_bps,
        )
        if net_r is None:
            continue

        simulated.append(
            {
                "symbol": sym,
                "source_skill": src,
                "signal_date": sig_date,
                "evaluation_date": str(row.get("evaluation_date") or sig_date)[:10],
                "raw_score": raw_score,
                "net_r": net_r,
                "exit_type": exit_type,
            }
        )

    overall = _summarize_r_series(simulated, risk_per_trade_pct=risk_per_trade_pct)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in simulated:
        grouped[item["source_skill"]].append(item)

    by_source = []
    for src_name, items in sorted(grouped.items()):
        stats = _summarize_r_series(items, risk_per_trade_pct=risk_per_trade_pct)
        stats.pop("equity_curve", None)
        by_source.append({"source": src_name, **stats})
    by_source.sort(
        key=lambda x: (
            x["expectancy_r"] if x["expectancy_r"] is not None else -999.0,
            x["trades"],
        ),
        reverse=True,
    )

    return {
        "market": mkt,
        "horizon_days": int(horizon),
        "params": {
            "min_score": min_score,
            "sources": sorted(allowed_sources) if allowed_sources else "all",
            "risk_per_trade_pct": risk_per_trade_pct,
            "stop_pct_fallback": stop_pct_fallback,
            "target_r_cap": target_r_cap,
            "stop_r_floor": stop_r_floor,
            "transaction_cost_bps": cost_bps,
        },
        "summary": overall,
        "by_source": by_source,
    }


def compare_profiles(
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    market: str = "TH",
    horizon: int = 20,
) -> dict[str, Any]:
    """Compare baseline vs market-tuned strategy profiles on the same ledger data."""
    mkt = market.upper()
    if mkt == "TH":
        profiles = [
            ("All Signals (Score >= 0)", {"min_score": 0.0, "target_r_cap": None}),
            (
                "SET CANSLIM Focus (All)",
                {"min_score": 0.0, "sources": ["canslim-screener"], "target_r_cap": 1.5},
            ),
            ("SET Tactical 1.5R Cap (Score >= 75)", {"min_score": 75.0, "target_r_cap": 1.5}),
            (
                "SET Dip-Buy Focus (1.5R Cap)",
                {"min_score": 72.0, "sources": ["thai-swing-dip"], "target_r_cap": 1.5},
            ),
        ]
    else:
        profiles = [
            ("All Signals (Score >= 0)", {"min_score": 0.0, "target_r_cap": None}),
            (
                "US CANSLIM Focus (All)",
                {"min_score": 0.0, "sources": ["canslim-screener"], "target_r_cap": None},
            ),
            ("US Swing 2.2R Cap (Score >= 50)", {"min_score": 50.0, "target_r_cap": 2.2}),
            ("High Conviction (Score >= 70)", {"min_score": 70.0, "target_r_cap": 2.2}),
        ]

    rows = []
    for label, opts in profiles:
        res = run_signal_replay(db_path, market=mkt, horizon=horizon, **opts)
        summary = dict(res["summary"])
        summary.pop("equity_curve", None)
        rows.append({"profile": label, **summary})

    return {
        "market": mkt,
        "horizon_days": int(horizon),
        "profiles": rows,
    }


def _score_bucket(raw_score: float | None) -> str:
    if raw_score is None:
        return "unknown"
    if raw_score >= 90.0:
        return "90+"
    if raw_score >= 80.0:
        return "80-89"
    if raw_score >= 70.0:
        return "70-79"
    if raw_score >= 60.0:
        return "60-69"
    return "<60"


def _score_prior(raw_score: float | None) -> float:
    if raw_score is None:
        return 0.5
    if raw_score >= 90.0:
        return 0.62
    if raw_score >= 80.0:
        return 0.587
    if raw_score >= 75.0:
        return 0.52
    return 0.45


def _benchmark_return_pct(
    db_path: Path | str,
    market: str,
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    """Compute buy-and-hold benchmark return over [start_date, end_date]."""
    mkt = market.upper()
    candidates = ("^SET.BK", "SET.BK", "TDEX.BK") if mkt == "TH" else ("SPY", "^GSPC")
    path = Path(db_path)
    if not path.exists() or not start_date or not end_date:
        return {"symbol": None, "start_date": start_date, "end_date": end_date, "return_pct": None}
    try:
        with sqlite3.connect(str(path), timeout=30.0) as conn:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "price_bar" not in tables:
                return {
                    "symbol": None,
                    "start_date": start_date,
                    "end_date": end_date,
                    "return_pct": None,
                }
            for sym in candidates:
                rows = conn.execute(
                    """SELECT date, close FROM price_bar
                       WHERE symbol = ? AND date >= ? AND date <= ? AND close IS NOT NULL
                       ORDER BY date ASC""",
                    (sym, start_date[:10], end_date[:10]),
                ).fetchall()
                if len(rows) >= 2 and float(rows[0][1]) > 0:
                    ret = (float(rows[-1][1]) - float(rows[0][1])) / float(rows[0][1]) * 100.0
                    return {
                        "symbol": sym,
                        "start_date": str(rows[0][0])[:10],
                        "end_date": str(rows[-1][0])[:10],
                        "return_pct": round(ret, 2),
                    }
    except (sqlite3.OperationalError, TypeError, ValueError):
        pass
    return {"symbol": None, "start_date": start_date, "end_date": end_date, "return_pct": None}


def compute_score_calibration(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Bucket simulated trades by raw_score and compute empirical win-rate + Brier score."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    brier_values: list[float] = []
    for t in trades:
        raw_score = _finite(t.get("raw_score"))
        bucket = _score_bucket(raw_score)
        grouped[bucket].append(t)
        outcome = 1.0 if float(t["net_r"]) > 0 else 0.0
        prior = _score_prior(raw_score)
        brier_values.append((prior - outcome) ** 2)

    buckets: dict[str, dict[str, Any]] = {}
    for bucket in ("90+", "80-89", "70-79", "60-69", "<60", "unknown"):
        items = grouped.get(bucket)
        if not items:
            continue
        n = len(items)
        wins = sum(1 for x in items if float(x["net_r"]) > 0)
        maes = [float(x["mae_pct"]) for x in items if x.get("mae_pct") is not None]
        mfes = [float(x["mfe_pct"]) for x in items if x.get("mfe_pct") is not None]
        briers = [
            (_score_prior(_finite(x.get("raw_score"))) - (1.0 if float(x["net_r"]) > 0 else 0.0))
            ** 2
            for x in items
        ]
        buckets[bucket] = {
            "trades": n,
            "win_rate": round(wins / n, 4),
            "avg_net_r": round(sum(float(x["net_r"]) for x in items) / n, 4),
            "avg_mae_pct": round(sum(maes) / len(maes), 4) if maes else None,
            "avg_mfe_pct": round(sum(mfes) / len(mfes), 4) if mfes else None,
            "brier_score": round(sum(briers) / len(briers), 4),
        }

    return {
        "total_trades": len(trades),
        "brier_score": round(sum(brier_values) / len(brier_values), 4) if brier_values else None,
        "buckets": buckets,
    }


def _simulate_rows(
    rows: list[dict[str, Any]],
    *,
    min_score: float,
    target_r_cap: float | None,
    stop_pct_fallback: float,
    stop_r_floor: float,
    cost_bps: float,
) -> list[dict[str, Any]]:
    simulated: list[dict[str, Any]] = []
    for row in rows:
        raw_score = _finite(row.get("raw_score"))
        if raw_score is not None and raw_score < min_score:
            continue
        net_r, exit_type = _simulate_trade_r(
            row,
            stop_pct_fallback=stop_pct_fallback,
            target_r_cap=target_r_cap,
            stop_r_floor=stop_r_floor,
            cost_bps=cost_bps,
        )
        if net_r is None:
            continue
        entry = _finite(row.get("entry_price"))
        stop = _finite(row.get("stop_price"))
        risk_pct = (
            (entry - stop) / entry
            if entry and stop and entry > stop > 0
            else max(stop_pct_fallback / 100.0, 0.01)
        )
        mae = _normalize_return_decimal(row.get("mae_pct"))
        mfe = _normalize_return_decimal(row.get("mfe_pct"))
        simulated.append(
            {
                "symbol": str(row.get("symbol") or "").upper(),
                "source_skill": str(row.get("source_skill") or "unknown").strip(),
                "signal_date": str(row.get("signal_date") or "")[:10],
                "evaluation_date": str(row.get("evaluation_date") or row.get("signal_date") or "")[
                    :10
                ],
                "raw_score": raw_score,
                "net_r": net_r,
                "exit_type": exit_type,
                "mae_pct": mae,
                "mfe_pct": mfe,
                "mfe_r": round(mfe / risk_pct, 3) if (mfe is not None and risk_pct > 0) else None,
            }
        )
    return simulated


def run_walk_forward_replay(
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    market: str = "TH",
    horizon: int = 20,
    train_ratio: float = 0.6,
    score_grid: tuple[float, ...] = (60.0, 65.0, 70.0, 75.0, 80.0, 85.0),
    target_r_grid: tuple[float | None, ...] = (1.5, 2.0, 2.5, None),
    min_train_trades: int = 5,
    risk_per_trade_pct: float = 1.0,
    stop_pct_fallback: float = 5.0,
    stop_r_floor: float = -1.0,
    transaction_cost_bps: float | None = None,
) -> dict[str, Any]:
    """Chronological walk-forward evaluation: tune on train split, verify on test split."""
    mkt = market.upper()
    cost_bps = (
        float(transaction_cost_bps)
        if transaction_cost_bps is not None
        else DEFAULT_ROUND_TRIP_COST_BPS.get(mkt, 15.0)
    )
    raw_rows = _load_completed_outcomes(db_path, mkt, horizon)
    seen: set[tuple[str, str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for row in raw_rows:
        sym = str(row.get("symbol") or "").upper()
        sig_dt = str(row.get("signal_date") or "")[:10]
        src = str(row.get("source_skill") or "unknown").strip().lower()
        key = (sym, sig_dt, src)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)

    total = len(deduped)
    split_idx = max(0, min(total, int(round(total * train_ratio))))
    train_rows = deduped[:split_idx]
    test_rows = deduped[split_idx:]

    best_params: dict[str, Any] = {"min_score": min(score_grid), "target_r_cap": None}
    best_exp: float | None = None
    best_train_summary = _summarize_r_series([], risk_per_trade_pct=risk_per_trade_pct)
    for min_sc in score_grid:
        for cap in target_r_grid:
            tr_sim = _simulate_rows(
                train_rows,
                min_score=min_sc,
                target_r_cap=cap,
                stop_pct_fallback=stop_pct_fallback,
                stop_r_floor=stop_r_floor,
                cost_bps=cost_bps,
            )
            tr_sum = _summarize_r_series(tr_sim, risk_per_trade_pct=risk_per_trade_pct)
            if tr_sum["trades"] < min_train_trades or tr_sum["expectancy_r"] is None:
                continue
            exp_val = float(tr_sum["expectancy_r"])
            if best_exp is None or exp_val > best_exp:
                best_exp = exp_val
                best_params = {"min_score": min_sc, "target_r_cap": cap}
                best_train_summary = tr_sum

    if best_exp is None:
        fallback_sim = _simulate_rows(
            train_rows,
            min_score=min(score_grid),
            target_r_cap=None,
            stop_pct_fallback=stop_pct_fallback,
            stop_r_floor=stop_r_floor,
            cost_bps=cost_bps,
        )
        best_train_summary = _summarize_r_series(
            fallback_sim, risk_per_trade_pct=risk_per_trade_pct
        )

    test_sim = _simulate_rows(
        test_rows,
        min_score=float(best_params["min_score"]),
        target_r_cap=best_params["target_r_cap"],
        stop_pct_fallback=stop_pct_fallback,
        stop_r_floor=stop_r_floor,
        cost_bps=cost_bps,
    )
    test_summary = _summarize_r_series(test_sim, risk_per_trade_pct=risk_per_trade_pct)
    test_summary.pop("equity_curve", None)
    best_train_summary.pop("equity_curve", None)

    all_sim = _simulate_rows(
        deduped,
        min_score=0.0,
        target_r_cap=best_params["target_r_cap"],
        stop_pct_fallback=stop_pct_fallback,
        stop_r_floor=stop_r_floor,
        cost_bps=cost_bps,
    )
    calibration = compute_score_calibration(all_sim)

    stopped_entry = sum(
        1
        for x in test_sim
        if x["exit_type"] == "stop" and (x.get("mfe_r") is None or float(x["mfe_r"]) < 0.5)
    )
    stopped_premature = sum(
        1
        for x in test_sim
        if x["exit_type"] == "stop" and x.get("mfe_r") is not None and float(x["mfe_r"]) >= 1.0
    )

    if test_rows:
        bm_start = str(test_rows[0].get("signal_date") or "")[:10]
        bm_end = str(
            test_rows[-1].get("evaluation_date") or test_rows[-1].get("signal_date") or ""
        )[:10]
    else:
        bm_start = ""
        bm_end = ""
    benchmark = _benchmark_return_pct(db_path, mkt, bm_start, bm_end)
    alpha_pct = None
    if benchmark.get("return_pct") is not None and test_summary["trades"] > 0:
        alpha_pct = round(
            float(test_summary["compounded_return_pct"]) - float(benchmark["return_pct"]), 2
        )

    return {
        "market": mkt,
        "horizon_days": int(horizon),
        "split": {
            "total_rows": total,
            "train_rows": len(train_rows),
            "test_rows": len(test_rows),
            "train_ratio": train_ratio,
        },
        "selected_params": best_params,
        "train": best_train_summary,
        "test": test_summary,
        "benchmark": benchmark,
        "alpha_pct": alpha_pct,
        "calibration": calibration,
        "entry_vs_exit": {
            "stopped_entry_failures": stopped_entry,
            "stopped_premature_stops": stopped_premature,
        },
    }


def _simulate_path_r(
    entry: float,
    forward_bars: list[dict[str, Any]],
    *,
    stop_pct: float,
    target_r: float,
    scale_out_r: float | None,
    scale_out_fraction: float,
    be_lock_r: float,
    cost_bps: float,
) -> tuple[float, bool, bool]:
    """Path-accurate bar-by-bar simulation (conservative: stop checked before target)."""
    risk = entry * (stop_pct / 100.0)
    stop = entry - risk
    target = entry + risk * target_r
    cost_r = (cost_bps / 10_000.0) / max(stop_pct / 100.0, 0.005)
    peak_r = 0.0
    scaled = False
    realized = 0.0
    rem = 1.0
    premature = False
    entry_fail = False
    exited = False

    for bar in forward_bars:
        close_v = _finite(bar.get("close")) or entry
        hi = _finite(bar.get("high"))
        lo = _finite(bar.get("low"))
        hi = hi if hi is not None else close_v
        lo = lo if lo is not None else close_v
        if lo <= stop:
            r_exit = (stop - entry) / risk
            realized += rem * r_exit
            if r_exit < 0:
                if peak_r >= 1.0:
                    premature = True
                elif peak_r < 0.5:
                    entry_fail = True
            exited = True
            break
        cur_hi_r = (hi - entry) / risk
        if cur_hi_r > peak_r:
            peak_r = cur_hi_r
        if scale_out_r is not None and not scaled and peak_r >= scale_out_r:
            realized += scale_out_fraction * scale_out_r
            rem -= scale_out_fraction
            scaled = True
            stop = max(stop, entry + risk * be_lock_r)
        if hi >= target:
            realized += rem * target_r
            exited = True
            break

    if not exited:
        last_close = _finite(forward_bars[-1].get("close")) or entry
        realized += rem * ((last_close - entry) / risk)
    return round(realized - cost_r, 4), premature, entry_fail


def sweep_stop_widths(
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    market: str = "TH",
    horizon: int = 20,
    stop_pct_grid: tuple[float, ...] = (3.5, 4.5, 5.5, 6.5, 7.5, 8.5),
    target_r: float = 2.5,
    scale_out_r: float | None = None,
    scale_out_fraction: float = 0.5,
    be_lock_r: float = 0.05,
    train_ratio: float = 0.6,
    transaction_cost_bps: float | None = None,
) -> dict[str, Any]:
    """Chronological train/OOS stop-width sweep using exact forward price bars."""
    mkt = market.upper()
    cost_bps = (
        float(transaction_cost_bps)
        if transaction_cost_bps is not None
        else DEFAULT_ROUND_TRIP_COST_BPS.get(mkt, 15.0)
    )
    raw_rows = _load_completed_outcomes(db_path, mkt, horizon)
    seen: set[tuple[str, str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for row in raw_rows:
        key = (
            str(row.get("symbol") or "").upper(),
            str(row.get("signal_date") or "")[:10],
            str(row.get("source_skill") or "unknown").strip().lower(),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)

    loaded_paths: list[tuple[dict[str, Any], float, list[dict[str, Any]]]] = []
    path = Path(db_path)
    if path.exists() and deduped:
        with sqlite3.connect(str(path), timeout=30.0) as conn:
            conn.row_factory = sqlite3.Row
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            has_bars = "price_bar" in tables
            for row in deduped:
                fwd: list[dict[str, Any]] = []
                entry = _finite(row.get("entry_price"))
                if has_bars:
                    bars = conn.execute(
                        """SELECT date, open, high, low, close FROM price_bar
                           WHERE UPPER(symbol) = ? AND date >= ? AND close IS NOT NULL
                           ORDER BY date ASC LIMIT ?""",
                        (
                            str(row.get("symbol") or "").upper(),
                            str(row.get("signal_date") or "")[:10],
                            int(horizon) + 1,
                        ),
                    ).fetchall()
                    if len(bars) >= 2:
                        entry = entry or _finite(bars[0]["close"])
                        fwd = [dict(b) for b in bars[1:]]
                if not fwd:
                    mae = _normalize_return_decimal(row.get("mae_pct"))
                    mfe = _normalize_return_decimal(row.get("mfe_pct"))
                    ret = _normalize_return_decimal(row.get("return_pct"))
                    if entry and entry > 0 and ret is not None:
                        fwd = [
                            {
                                "date": str(row.get("evaluation_date") or ""),
                                "high": entry * (1.0 + (mfe if mfe is not None else max(0.0, ret))),
                                "low": entry * (1.0 + (mae if mae is not None else min(0.0, ret))),
                                "close": entry * (1.0 + ret),
                            }
                        ]
                if entry and entry > 0 and fwd:
                    loaded_paths.append((row, float(entry), fwd))

    total = len(loaded_paths)
    split_idx = max(0, min(total, int(round(total * train_ratio))))
    train_items = loaded_paths[:split_idx]
    test_items = loaded_paths[split_idx:]

    def _eval_items(
        items: list[tuple[dict[str, Any], float, list[dict[str, Any]]]], stop_pct: float
    ) -> dict[str, Any]:
        trades: list[dict[str, Any]] = []
        prem = 0
        ef = 0
        for row, entry, fwd in items:
            net_r, is_prem, is_ef = _simulate_path_r(
                entry,
                fwd,
                stop_pct=stop_pct,
                target_r=target_r,
                scale_out_r=scale_out_r,
                scale_out_fraction=scale_out_fraction,
                be_lock_r=be_lock_r,
                cost_bps=cost_bps,
            )
            prem += int(is_prem)
            ef += int(is_ef)
            trades.append(
                {
                    "net_r": net_r,
                    "signal_date": row.get("signal_date"),
                    "evaluation_date": row.get("evaluation_date"),
                }
            )
        summary = _summarize_r_series(trades, risk_per_trade_pct=1.0)
        return {
            "expectancy_r": summary["expectancy_r"],
            "win_rate": summary["win_rate"],
            "profit_factor": summary["profit_factor"],
            "total_r": summary["total_r"],
            "premature_stops": prem,
            "entry_failures": ef,
        }

    results: list[dict[str, Any]] = []
    best_stop: float | None = None
    best_train_exp: float | None = None
    for sp in stop_pct_grid:
        all_m = _eval_items(loaded_paths, float(sp))
        tr_m = _eval_items(train_items, float(sp))
        te_m = _eval_items(test_items, float(sp))
        results.append(
            {
                "stop_pct": float(sp),
                "all_expectancy_r": all_m["expectancy_r"],
                "all_win_rate": all_m["win_rate"],
                "all_profit_factor": all_m["profit_factor"],
                "all_total_r": all_m["total_r"],
                "premature_stops": all_m["premature_stops"],
                "entry_failures": all_m["entry_failures"],
                "train_expectancy_r": tr_m["expectancy_r"],
                "test_expectancy_r": te_m["expectancy_r"],
                "test_win_rate": te_m["win_rate"],
                "test_profit_factor": te_m["profit_factor"],
            }
        )
        tr_exp = tr_m["expectancy_r"]
        if tr_exp is not None and (best_train_exp is None or float(tr_exp) > best_train_exp):
            best_train_exp = float(tr_exp)
            best_stop = float(sp)

    return {
        "market": mkt,
        "horizon_days": int(horizon),
        "total_signals": total,
        "train_size": len(train_items),
        "test_size": len(test_items),
        "target_r": target_r,
        "scale_out_r": scale_out_r,
        "results": results,
        "recommended_stop_pct": best_stop,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Signal Ledger Replay Backtest Engine.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--market", default="TH", choices=["TH", "US", "th", "us"])
    parser.add_argument("--horizon", type=int, default=20, choices=[5, 20, 60])
    parser.add_argument("--min-score", type=float, default=70.0)
    parser.add_argument("--target-r-cap", type=float, default=None)
    parser.add_argument("--risk-pct", type=float, default=1.0)
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--walk-forward", action="store_true")
    parser.add_argument("--calibration", action="store_true")
    parser.add_argument("--stop-sweep", action="store_true")
    parser.add_argument("--output-json", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.stop_sweep:
        result = sweep_stop_widths(
            args.db_path,
            market=args.market,
            horizon=args.horizon,
            target_r=args.target_r_cap if args.target_r_cap is not None else 2.5,
        )
    elif args.walk_forward:
        result = run_walk_forward_replay(
            args.db_path,
            market=args.market,
            horizon=args.horizon,
            risk_per_trade_pct=args.risk_pct,
        )
    elif args.calibration:
        rows = _load_completed_outcomes(args.db_path, args.market.upper(), args.horizon)
        cost_bps = DEFAULT_ROUND_TRIP_COST_BPS.get(args.market.upper(), 15.0)
        sim = _simulate_rows(
            rows,
            min_score=0.0,
            target_r_cap=args.target_r_cap,
            stop_pct_fallback=5.0,
            stop_r_floor=-1.0,
            cost_bps=cost_bps,
        )
        result = {
            "market": args.market.upper(),
            "horizon_days": int(args.horizon),
            "calibration": compute_score_calibration(sim),
        }
    elif args.compare:
        result = compare_profiles(args.db_path, market=args.market, horizon=args.horizon)
    else:
        result = run_signal_replay(
            args.db_path,
            market=args.market,
            horizon=args.horizon,
            min_score=args.min_score,
            target_r_cap=args.target_r_cap,
            risk_per_trade_pct=args.risk_pct,
        )

    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(output, encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
