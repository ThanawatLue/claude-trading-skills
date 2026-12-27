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
            ("Baseline (All, Score >= 70)", {"min_score": 70.0, "target_r_cap": None}),
            ("High Conviction (Score >= 80)", {"min_score": 80.0, "target_r_cap": None}),
            ("SET Tactical 1.5R Cap (Score >= 75)", {"min_score": 75.0, "target_r_cap": 1.5}),
            (
                "SET Dip-Buy Focus (1.5R Cap)",
                {"min_score": 72.0, "sources": ["thai-swing-dip"], "target_r_cap": 1.5},
            ),
        ]
    else:
        profiles = [
            ("Baseline (All, Score >= 70)", {"min_score": 70.0, "target_r_cap": None}),
            ("High Conviction (Score >= 80)", {"min_score": 80.0, "target_r_cap": None}),
            ("US Swing 2.2R Cap (Score >= 75)", {"min_score": 75.0, "target_r_cap": 2.2}),
            (
                "US CANSLIM + VCP Focus",
                {
                    "min_score": 75.0,
                    "sources": ["canslim-screener", "vcp-screener"],
                    "target_r_cap": 2.2,
                },
            ),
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Signal Ledger Replay Backtest Engine.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--market", default="TH", choices=["TH", "US", "th", "us"])
    parser.add_argument("--horizon", type=int, default=20, choices=[5, 20, 60])
    parser.add_argument("--min-score", type=float, default=70.0)
    parser.add_argument("--target-r-cap", type=float, default=None)
    parser.add_argument("--risk-pct", type=float, default=1.0)
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--output-json", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.compare:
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
