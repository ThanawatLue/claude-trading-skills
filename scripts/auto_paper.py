"""Auto-paper qualifying ledger signals.

This script opens simulated paper positions only. It never submits broker orders.
Signals must be recent, have an entry price, pass a score threshold, and not
already have an open paper position or prior signal-paper link.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from trading_core.clock import isoformat_seconds, utc_now

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import auto_paper_gates, decision_engine, signal_ledger

PAPER_SCRIPT_DIR = PROJECT_ROOT / "skills" / "paper-trade-simulator" / "scripts"
if str(PAPER_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(PAPER_SCRIPT_DIR))

from paper_trade import open_position  # noqa: E402


@dataclass(frozen=True)
class AutoPaperConfig:
    market: str | None = None
    min_score: float = 70.0
    max_age_days: int = 10
    max_new_positions: int = 3
    max_open_positions: int | None = None
    high_score_override_min: float | None = None
    max_open_positions_with_override: int | None = None
    shares: int = 100
    derive_missing_risk: bool = True
    default_stop_pct: float = 8.0
    target_r: float = 2.0
    source_rules: dict[str, dict[str, float]] = field(default_factory=dict)
    as_of: date | None = None
    now: datetime | None = None
    transaction_cost_bps: float = 0.0
    fee_model: dict[str, Any] = field(default_factory=dict)
    account_size: float | None = None
    risk_per_trade_pct: float | None = None
    max_position_pct: float | None = None
    max_portfolio_heat_pct: float | None = None
    board_lot_size: int = 100
    replacement_min_score_gap: float = 10.0
    replacement_max_unrealized_r: float = 0.25
    dynamic_decision: bool = False
    min_confirmation_score: float = 0.6
    min_expected_net_r: float = 0.0
    cooldown_after_loss_days: int = 2
    preserve_signal_plan: bool = False
    dry_run: bool = True
    execution_mode: str | None = None
    enabled: bool = True
    kill_switch: bool = False
    require_dual_check: bool = False
    require_regime_gate: bool = False
    regime_recommendation: str | None = None
    regime_policy: dict[str, dict[str, Any]] = field(default_factory=dict)
    hold_style: str = "overnight"
    require_verified_earnings: bool | None = None
    dual_check_bars: bool = True
    fingerprint_block: bool = True
    fingerprint_min_closed: int = 2
    fingerprint_min_win_rate: float = 0.4
    fingerprint_max_avg_realized_r: float = -0.25
    use_dynamic_atr: bool = False
    atr_multiplier: float = 1.2
    stop_pct_min: float | None = None
    stop_pct_cap: float | None = None
    use_sector_filter: bool = False
    min_sector_relative_return: float = -2.0
    enrich_features_from_bars: bool = True
    require_confirmation_features: bool = False
    use_intelligence_filter: bool = False
    intelligence_allow_network: bool = False
    use_nvdr_filter: bool = False
    use_calibrated_prior: bool = False
    calibration_min_samples: int = 10


def _as_of(config: AutoPaperConfig) -> date:
    return config.as_of or date.today()


def _now(config: AutoPaperConfig) -> datetime:
    return config.now or utc_now()


def _set_tick_size(price: float) -> Decimal:
    if price < 2:
        return Decimal("0.01")
    if price < 5:
        return Decimal("0.02")
    if price < 10:
        return Decimal("0.05")
    if price < 25:
        return Decimal("0.10")
    if price < 100:
        return Decimal("0.25")
    if price < 200:
        return Decimal("0.50")
    if price < 400:
        return Decimal("1.00")
    return Decimal("2.00")


def _round_to_set_tick(price: float, direction: str) -> float:
    """Round a Thai equity price to a valid SET board-lot tick."""
    value = Decimal(str(price))
    tick = _set_tick_size(float(value))
    rounding = ROUND_CEILING if direction == "up" else ROUND_FLOOR
    return float((value / tick).to_integral_value(rounding=rounding) * tick)


def _th_market_is_open(now: datetime) -> bool:
    local = now.astimezone(ZoneInfo("Asia/Bangkok"))
    if local.weekday() >= 5:
        return False
    current = local.timetz().replace(tzinfo=None)
    return (time(10, 0) <= current < time(12, 30)) or (time(14, 0) <= current < time(16, 30))


def _source_rule(signal: sqlite3.Row, config: AutoPaperConfig) -> dict[str, float]:
    return config.source_rules.get(signal["source_skill"], {})


def _source_min_score(signal: sqlite3.Row, config: AutoPaperConfig) -> float:
    return float(_source_rule(signal, config).get("min_score", config.min_score))


def _source_max_age_days(signal: sqlite3.Row, config: AutoPaperConfig) -> int:
    return int(_source_rule(signal, config).get("max_age_days", config.max_age_days))


def _source_enabled(signal: sqlite3.Row, config: AutoPaperConfig) -> bool:
    enabled = _source_rule(signal, config).get("enabled", True)
    return bool(enabled)


def _source_max_new_per_run(signal: sqlite3.Row, config: AutoPaperConfig) -> int | None:
    rule = _source_rule(signal, config)
    if "max_new_per_run" not in rule:
        return None
    return int(rule["max_new_per_run"])


def _source_max_open(signal: sqlite3.Row, config: AutoPaperConfig) -> int | None:
    rule = _source_rule(signal, config)
    if "max_open" not in rule:
        return None
    return int(rule["max_open"])


def _normalize_source(source: str | None) -> str:
    return str(source or "manual").strip().lower().replace(" ", "-")


def _open_source_counts(conn: sqlite3.Connection, market: str | None = None) -> dict[str, int]:
    where = "WHERE status = 'open'"
    params: list[Any] = []
    if market:
        where += " AND market = ?"
        params.append(market.upper())
    try:
        rows = conn.execute(f"SELECT source FROM paper_trade {where}", params).fetchall()
    except sqlite3.OperationalError:
        return {}
    counts: dict[str, int] = {}
    for row in rows:
        key = _normalize_source(row["source"])
        counts[key] = counts.get(key, 0) + 1
    return counts


def _fingerprint_reason(
    conn: sqlite3.Connection,
    symbol: str,
    source_skill: str | None,
    config: AutoPaperConfig,
    cache: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> str | None:
    if not config.fingerprint_block:
        return None
    index = cache
    if index is None:
        index = auto_paper_gates.summarize_symbol_source_stats(conn, market=config.market)
    key = (symbol.upper(), _normalize_source(source_skill))
    blocked, reason = auto_paper_gates.evaluate_fingerprint_block(
        index.get(key),
        min_closed=config.fingerprint_min_closed,
        min_win_rate=config.fingerprint_min_win_rate,
        max_avg_realized_r=config.fingerprint_max_avg_realized_r,
    )
    return reason if blocked else None


def _entry_session_is_valid(signal: sqlite3.Row, config: AutoPaperConfig) -> bool:
    if (signal["market"] or "").upper() != "TH":
        return True
    return _th_market_is_open(_now(config)) and signal["signal_date"] == _as_of(config).isoformat()


def _open_symbols(conn: sqlite3.Connection, market: str | None = None) -> set[str]:
    where = "WHERE status = 'open'"
    params: list[Any] = []
    if market:
        where += " AND market = ?"
        params.append(market.upper())
    try:
        rows = conn.execute(f"SELECT symbol FROM paper_trade {where}", params).fetchall()
    except sqlite3.OperationalError:
        return set()
    return {r["symbol"].upper() for r in rows}


def _open_positions(conn: sqlite3.Connection, market: str | None = None) -> list[sqlite3.Row]:
    where = "WHERE status = 'open'"
    params: list[Any] = []
    if market:
        where += " AND market = ?"
        params.append(market.upper())
    try:
        return conn.execute(f"SELECT * FROM paper_trade {where}", params).fetchall()
    except sqlite3.OperationalError:
        return []


def _regime_state(config: AutoPaperConfig) -> dict[str, Any]:
    if not config.require_regime_gate and not config.regime_recommendation:
        return {
            "recommendation": config.regime_recommendation,
            "allow_open": True,
            "risk_scale": 1.0,
            "reason": None,
            "regime_allowed": True,
        }
    resolved = auto_paper_gates.resolve_regime_policy(
        config.regime_recommendation, config.regime_policy or None
    )
    if not config.require_regime_gate and config.regime_recommendation is None:
        resolved = {
            "recommendation": None,
            "allow_open": True,
            "risk_scale": 1.0,
            "reason": None,
        }
    resolved["regime_allowed"] = str(resolved.get("recommendation") or "") == "NEW_ENTRY_ALLOWED"
    return resolved


def _effective_risk_per_trade_pct(config: AutoPaperConfig) -> float | None:
    if config.risk_per_trade_pct is None:
        return None
    scale = float(_regime_state(config).get("risk_scale") or 1.0)
    return float(config.risk_per_trade_pct) * scale


def _risk_sized_shares(entry: float, stop: float, config: AutoPaperConfig) -> int:
    """Return a board-lot size constrained by account risk and position value."""
    risk_pct = _effective_risk_per_trade_pct(config)
    if config.account_size is not None and risk_pct is not None:
        if risk_pct <= 0:
            return 0
        risk_per_share = entry - stop
        if risk_per_share <= 0:
            return 0
        risk_budget = config.account_size * risk_pct / 100
        raw_shares = int(risk_budget // risk_per_share)
        position_cap = (
            config.account_size * config.max_position_pct / 100
            if config.max_position_pct
            else config.account_size
        )
        shares = min(raw_shares, int(position_cap // entry)) if entry > 0 else 0
        lot = max(1, int(config.board_lot_size))
        board_lot_shares = (shares // lot) * lot
        if lot > 1 and board_lot_shares == 0 and raw_shares > 0:
            if lot * entry <= position_cap and lot * risk_per_share <= config.account_size * 0.015:
                board_lot_shares = lot
        return board_lot_shares
    return config.shares


def _candidate_from_prices(
    row: sqlite3.Row,
    config: AutoPaperConfig,
    prices: tuple[float, float, float],
) -> dict[str, Any] | None:
    entry, stop, target = prices
    shares = _risk_sized_shares(entry, stop, config)
    if shares <= 0:
        return None
    initial_risk = (entry - stop) * shares
    return {
        "signal_id": row["signal_id"],
        "symbol": row["symbol"],
        "market": row["market"],
        "source_skill": row["source_skill"],
        "raw_score": row["raw_score"],
        "signal_date": row["signal_date"],
        "entry": round(entry, 4),
        "stop": round(stop, 4),
        "target": round(target, 4),
        "shares": shares,
        "initial_risk": round(initial_risk, 2),
        "position_value": round(entry * shares, 2),
        "risk_pct_of_account": (
            round(initial_risk / config.account_size * 100, 3) if config.account_size else None
        ),
        "transaction_cost_bps": config.transaction_cost_bps,
        "risk_scale": _regime_state(config).get("risk_scale"),
        "regime_recommendation": _regime_state(config).get("recommendation"),
    }


def _require_verified_earnings(config: AutoPaperConfig) -> bool:
    if config.require_verified_earnings is not None:
        return bool(config.require_verified_earnings)
    return False


def _dual_check_for_row(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    config: AutoPaperConfig,
) -> dict[str, Any] | None:
    if not config.require_dual_check:
        return None
    # Regime open/size policy is enforced separately via `_regime_state`.
    # Dual-Check here validates setup quality (state, pivot, RS, earnings, etc.).
    bars_lookup = auto_paper_gates.bars_lookup_from_conn(conn) if config.dual_check_bars else None
    return auto_paper_gates.evaluate_signal_dual_check(
        symbol=row["symbol"],
        raw_score=row["raw_score"],
        source_skill=row["source_skill"],
        payload=_payload(row),
        regime_allowed=True,
        hold_style=config.hold_style,
        bars_lookup=bars_lookup,
        earnings_lookup=None,
        require_verified_earnings=_require_verified_earnings(config),
    )


def _would_exceed_heat(open_heat: float, candidate_risk: float, config: AutoPaperConfig) -> bool:
    if not config.account_size or not config.max_portfolio_heat_pct:
        return False
    heat_budget = config.account_size * config.max_portfolio_heat_pct / 100
    return open_heat + candidate_risk > heat_budget


def _linked_signals(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT signal_id FROM signal_paper_link").fetchall()
    return {r["signal_id"] for r in rows}


def _open_capacity_for_score(config: AutoPaperConfig, score: float | None) -> int | None:
    base_capacity = config.max_open_positions
    if (
        config.high_score_override_min is not None
        and config.max_open_positions_with_override is not None
        and score is not None
        and float(score) >= float(config.high_score_override_min)
    ):
        if base_capacity is None:
            return config.max_open_positions_with_override
        return max(base_capacity, config.max_open_positions_with_override)
    return base_capacity


def _compute_symbol_atr_pct(
    conn: sqlite3.Connection,
    symbol: str,
    as_of: date | None = None,
) -> float | None:
    """Calculate 14-period ATR % of close for symbol up to as_of date."""
    candidates = [symbol, symbol.replace(".BK", ""), f"{symbol}.BK"]
    seen: set[str] = set()
    rows = None
    for key in candidates:
        key = key.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        try:
            where = ["symbol = ?", "high IS NOT NULL", "low IS NOT NULL", "close IS NOT NULL"]
            params: list[Any] = [key]
            if as_of:
                where.append("date <= ?")
                params.append(as_of.isoformat())
            sql = f"""SELECT high, low, close FROM price_bar
                     WHERE {" AND ".join(where)}
                     ORDER BY date ASC"""
            rows = conn.execute(sql, params).fetchall()
            if rows and len(rows) >= 15:
                break
        except sqlite3.OperationalError:
            return None
    if not rows or len(rows) < 15:
        return None

    valid_bars = [
        r for r in rows if r["high"] is not None and r["low"] is not None and r["close"] is not None
    ]
    if len(valid_bars) < 15:
        return None

    recent_bars = valid_bars[-15:]
    tr_list = []
    for i in range(1, len(recent_bars)):
        try:
            b_high = float(recent_bars[i]["high"])
            b_low = float(recent_bars[i]["low"])
            prev_c = float(recent_bars[i - 1]["close"])
            tr = max(b_high - b_low, abs(b_high - prev_c), abs(b_low - prev_c))
            tr_list.append(tr)
        except (TypeError, ValueError):
            continue

    if len(tr_list) < 14:
        return None
    atr14 = sum(tr_list[-14:]) / 14.0
    try:
        last_close = float(recent_bars[-1]["close"])
    except (TypeError, ValueError):
        return None
    if last_close <= 0:
        return None
    return (atr14 / last_close) * 100.0


def _load_symbol_bars(
    conn: sqlite3.Connection,
    symbol: str,
    as_of: date | None = None,
    limit: int = 260,
) -> list[dict[str, Any]]:
    """Load chronological OHLCV bars for a symbol up to as_of date."""
    sym_upper = symbol.upper().strip()
    candidates = list(dict.fromkeys([sym_upper, sym_upper.replace(".BK", ""), f"{sym_upper}.BK"]))
    for key in candidates:
        if not key:
            continue
        try:
            where = ["symbol = ?", "close IS NOT NULL"]
            params: list[Any] = [key]
            if as_of:
                where.append("date <= ?")
                params.append(as_of.isoformat())
            rows = conn.execute(
                f"""SELECT date, open, high, low, close, volume
                    FROM price_bar
                    WHERE {" AND ".join(where)}
                    ORDER BY date ASC""",
                params,
            ).fetchall()
            if rows:
                return [dict(r) for r in rows[-limit:]]
        except sqlite3.OperationalError:
            return []
    return []


def _load_benchmark_bars(
    conn: sqlite3.Connection,
    market: str = "TH",
    as_of: date | None = None,
    limit: int = 260,
) -> list[dict[str, Any]]:
    """Load benchmark OHLCV bars for TH (^SET.BK/SET.BK/TDEX.BK) or US (SPY/^GSPC)."""
    mkt = (market or "TH").upper()
    candidates = ("^SET.BK", "SET.BK", "TDEX.BK") if mkt == "TH" else ("SPY", "^GSPC")
    best: list[dict[str, Any]] = []
    for sym in candidates:
        bars = _load_symbol_bars(conn, sym, as_of=as_of, limit=limit)
        if len(bars) >= 21:
            return bars
        if len(bars) > len(best):
            best = bars
    return best


def _check_sector_rs_alignment(
    conn: sqlite3.Connection,
    symbol: str,
    as_of: date | None = None,
    min_relative_return: float = -2.0,
    market: str = "TH",
) -> bool:
    """Return True if symbol's 20d return >= benchmark 20d return + min_relative_return."""
    try:
        bench_bars = _load_benchmark_bars(conn, market=market, as_of=as_of)
        if len(bench_bars) < 21:
            return True
        c_now = float(bench_bars[-1]["close"])
        c_past = float(bench_bars[-21]["close"])
        if c_past <= 0:
            return True
        bench_ret = ((c_now - c_past) / c_past) * 100.0

        sym_bars = _load_symbol_bars(conn, symbol, as_of=as_of)
        if len(sym_bars) < 21:
            return True
        sym_c_now = float(sym_bars[-1]["close"])
        sym_c_past = float(sym_bars[-21]["close"])
        if sym_c_past <= 0:
            return True
        sym_ret = ((sym_c_now - sym_c_past) / sym_c_past) * 100.0

        return (sym_ret - bench_ret) >= min_relative_return
    except (sqlite3.OperationalError, TypeError, ValueError):
        return True


def _evaluate_intelligence_for_row(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    config: AutoPaperConfig,
    stock_bars: list[dict[str, Any]],
    bench_bars: list[dict[str, Any]],
) -> Any | None:
    if not config.use_intelligence_filter:
        return None
    from scripts import market_intelligence_filter

    feats = decision_engine.compute_features_from_bars(stock_bars) if stock_bars else {}
    payload = _payload(row)
    price = float(
        row["entry_price"]
        or feats.get("price")
        or payload.get("price")
        or payload.get("close")
        or 0.0
    )
    dollar_volume = float(feats.get("dollar_volume") or 0.0)
    sma_200 = feats.get("sma200")
    sma_200_slope = float(feats.get("sma200_slope") or 0.0)

    stock_series = None
    bench_series = None
    if len(stock_bars) >= 21 and len(bench_bars) >= 21:
        try:
            import pandas as pd

            stock_series = pd.Series([float(b["close"]) for b in stock_bars[-65:]])
            bench_series = pd.Series([float(b["close"]) for b in bench_bars[-65:]])
        except Exception:
            stock_series = None
            bench_series = None

    return market_intelligence_filter.evaluate_stock_intelligence(
        symbol=str(row["symbol"]),
        price=price,
        market=str(row["market"] or config.market or "TH"),
        dollar_volume=dollar_volume,
        sma_200=sma_200,
        sma_200_slope=sma_200_slope,
        stock_bars=stock_series,
        benchmark_bars=bench_series,
        allow_network=bool(config.intelligence_allow_network),
        conn=conn,
        as_of=_as_of(config),
    )


def _evaluate_nvdr_for_row(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    config: AutoPaperConfig,
    stock_bars: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not config.use_nvdr_filter or (row["market"] or "").upper() != "TH":
        return None
    sym = str(row["symbol"]).upper().replace(".BK", "")
    try:
        flow = conn.execute(
            """SELECT net_val, net_vol, nvdr_ratio
               FROM nvdr_flow
               WHERE UPPER(symbol) = ?
               ORDER BY date DESC
               LIMIT 5""",
            (sym,),
        ).fetchall()
    except sqlite3.OperationalError:
        return None
    if not flow:
        return {"status": "NO_DATA", "is_bull_trap": False, "score_modifier": 0.0}

    payload = _payload(row)
    price_change_pct = 0.0
    if len(stock_bars) >= 2:
        prev_c = float(stock_bars[-2]["close"] or 0.0)
        cur_c = float(stock_bars[-1]["close"] or 0.0)
        if prev_c > 0:
            price_change_pct = (cur_c - prev_c) / prev_c * 100.0
    elif payload.get("change_pct") is not None:
        try:
            price_change_pct = float(payload["change_pct"])
        except (TypeError, ValueError):
            price_change_pct = 0.0

    net_val_1d = float(flow[0][0] or 0.0)
    net_vol_1d = int(flow[0][1] or 0)
    nvdr_ratio_1d = float(flow[0][2] or 0.0)
    net_val_5d = sum(float(r[0] or 0.0) for r in flow)

    is_price_up = price_change_pct > 0.5
    heavy_dump_1d = net_val_1d <= -10_000_000.0
    heavy_dump_5d = net_val_5d <= -25_000_000.0
    relative_dump = net_vol_1d < 0 and nvdr_ratio_1d >= 15.0 and net_val_1d <= -5_000_000.0
    if is_price_up and (heavy_dump_1d or heavy_dump_5d or relative_dump):
        return {
            "status": "DIVERGENCE_BULL_TRAP",
            "is_bull_trap": True,
            "score_modifier": -25.0,
        }

    heavy_buy_1d = net_val_1d >= 10_000_000.0 and net_vol_1d > 0
    heavy_buy_5d = net_val_5d >= 30_000_000.0 and net_vol_1d >= 0
    if heavy_buy_1d or heavy_buy_5d:
        return {
            "status": "ACCUMULATION",
            "is_bull_trap": False,
            "score_modifier": 15.0,
        }
    return {"status": "NEUTRAL", "is_bull_trap": False, "score_modifier": 0.0}


def _derive_prices(
    signal: sqlite3.Row,
    config: AutoPaperConfig,
    conn: sqlite3.Connection | None = None,
) -> tuple[float, float, float] | None:
    entry = signal["entry_price"]
    if entry is None or entry <= 0:
        return None
    stop = signal["stop_price"]
    target = signal["target_price"]
    if (stop is None or target is None) and config.derive_missing_risk:
        risk = entry * (config.default_stop_pct / 100.0)
        stop = entry - risk
        target = entry + (risk * config.target_r)
    if stop is None or target is None:
        return None
    source_rule = _source_rule(signal, config)
    if not config.preserve_signal_plan:
        use_dynamic_atr = source_rule.get(
            "use_dynamic_atr", getattr(config, "use_dynamic_atr", False)
        )
        if use_dynamic_atr and conn is not None:
            atr_pct = _compute_symbol_atr_pct(conn, signal["symbol"], _as_of(config))
            if atr_pct is not None and atr_pct > 0:
                atr_mult = float(
                    source_rule.get("atr_multiplier", getattr(config, "atr_multiplier", 1.2))
                )
                dyn_min = source_rule.get(
                    "stop_pct_min",
                    source_rule.get("min_stop_pct", getattr(config, "stop_pct_min", None)),
                )
                dyn_cap = source_rule.get("stop_pct_cap", getattr(config, "stop_pct_cap", None))
                stop_pct_min = float(dyn_min if dyn_min is not None else 5.0)
                stop_pct_cap = float(dyn_cap if dyn_cap is not None else 6.5)
                effective_stop_pct = max(stop_pct_min, min(stop_pct_cap, atr_mult * atr_pct))
                risk = entry * (effective_stop_pct / 100.0)
                stop = entry - risk
                target_r = float(source_rule.get("target_r", config.target_r))
                target = entry + (risk * target_r)

        stop_pct_cap = source_rule.get("stop_pct_cap", getattr(config, "stop_pct_cap", None))
        if stop_pct_cap is not None:
            max_risk = entry * (float(stop_pct_cap) / 100.0)
            if entry - stop > max_risk:
                stop = entry - max_risk
        stop_pct_min = source_rule.get(
            "stop_pct_min",
            source_rule.get("min_stop_pct", getattr(config, "stop_pct_min", None)),
        )
        if stop_pct_min is not None:
            min_risk = entry * (float(stop_pct_min) / 100.0)
            if entry - stop < min_risk:
                stop = entry - min_risk
        risk = entry - stop
        if "target_r" in source_rule:
            target = entry + (risk * float(source_rule["target_r"]))
        else:
            capped_target = entry + (risk * float(config.target_r))
            if capped_target < target:
                target = capped_target
    if not (0 < stop < entry < target):
        return None
    if (signal["market"] or "").upper() == "TH":
        entry = _round_to_set_tick(float(entry), "up")
        stop = _round_to_set_tick(float(stop), "down")
        target = _round_to_set_tick(float(target), "down")
    if not (0 < stop < entry < target):
        return None
    return float(entry), float(stop), float(target)


def _payload(row: sqlite3.Row) -> dict[str, Any]:
    raw = row["payload_json"] if "payload_json" in row.keys() else None
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}


def _history_context(
    conn: sqlite3.Connection, row: sqlite3.Row, config: AutoPaperConfig
) -> dict[str, Any]:
    """Build stock-level history for the dynamic decision trace."""
    empty = {
        "closed_count": 0,
        "wins": 0,
        "losses": 0,
        "sum_realized_r": 0.0,
        "avg_loss_r": -1.0,
        "cooldown_active": False,
        "last_exit_at": None,
    }
    try:
        rows = conn.execute(
            """SELECT status, realized_r, exit_at FROM paper_trade
               WHERE symbol=? AND market=? AND status != 'open'
               ORDER BY exit_at DESC""",
            (row["symbol"].upper(), row["market"].upper()),
        ).fetchall()
    except sqlite3.OperationalError:
        return empty

    closed = [r for r in rows if r["realized_r"] is not None]
    if not closed:
        return empty
    wins = sum(1 for r in closed if float(r["realized_r"]) > 0)
    losses = sum(1 for r in closed if float(r["realized_r"]) < 0)
    loss_values = [float(r["realized_r"]) for r in closed if float(r["realized_r"]) < 0]
    last = closed[0]
    cooldown_active = False
    if float(last["realized_r"]) < 0 and last["exit_at"]:
        try:
            exit_at = datetime.fromisoformat(str(last["exit_at"]).replace("Z", "+00:00"))
            elapsed = (_as_of(config) - exit_at.astimezone(timezone.utc).date()).days
            cooldown_active = elapsed <= int(config.cooldown_after_loss_days)
        except ValueError:
            cooldown_active = False
    return {
        "closed_count": len(closed),
        "wins": wins,
        "losses": losses,
        "sum_realized_r": round(sum(float(r["realized_r"]) for r in closed), 4),
        "avg_loss_r": round(sum(loss_values) / len(loss_values), 4) if loss_values else -1.0,
        "cooldown_active": cooldown_active,
        "last_exit_at": last["exit_at"],
    }


def _decision_trace(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    candidate: dict[str, Any],
    config: AutoPaperConfig,
    *,
    stock_bars: list[dict[str, Any]] | None = None,
    calibrated_prior: dict[str, Any] | None = None,
    intelligence_modifier: float = 0.0,
    nvdr_modifier: float = 0.0,
) -> dict[str, Any]:
    history = _history_context(conn, row, config)
    payload = _payload(row)
    source_rule = _source_rule(row, config)
    use_scale_out = bool(source_rule.get("use_scale_out", False))
    context: dict[str, Any] = {
        "symbol": row["symbol"],
        "market": row["market"],
        "source_skill": row["source_skill"],
        "raw_score": row["raw_score"],
        "payload": payload,
        "entry": candidate["entry"],
        "stop": candidate["stop"],
        "target": candidate["target"],
        "transaction_cost_bps": candidate["transaction_cost_bps"],
        "history": history,
        "cooldown_active": history["cooldown_active"],
        "min_confirmation_score": config.min_confirmation_score,
        "min_expected_net_r": config.min_expected_net_r,
        "require_confirmation_features": config.require_confirmation_features,
        "use_calibrated_prior": config.use_calibrated_prior,
        "calibration_min_samples": config.calibration_min_samples,
        "calibrated_prior": calibrated_prior,
        "intelligence_modifier": intelligence_modifier,
        "nvdr_modifier": nvdr_modifier,
        "regime_recommendation": _regime_state(config).get("recommendation"),
    }
    if config.enrich_features_from_bars and stock_bars:
        context["bars"] = stock_bars
    if use_scale_out:
        context["scale_out_r"] = source_rule.get("scale_out_r")
        context["scale_out_fraction"] = source_rule.get("scale_out_fraction")
    trace = decision_engine.evaluate_signal(context)
    trace["execution"]["preserve_signal_plan"] = config.preserve_signal_plan
    plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else {}
    trace["execution"]["source_plan"] = {
        "entry": plan.get("entry"),
        "stop": plan.get("stop"),
        "target": plan.get("target"),
    }
    return trace


def eligible_signals(conn: sqlite3.Connection, config: AutoPaperConfig) -> list[dict[str, Any]]:
    if auto_paper_gates.is_kill_switch_active(
        enabled=config.enabled, kill_switch=config.kill_switch
    ):
        return []

    regime = _regime_state(config)
    if config.require_regime_gate and not regime.get("allow_open"):
        return []

    open_positions = _open_positions(conn, config.market)
    open_symbols = {row["symbol"].upper() for row in open_positions}
    open_by_source = _open_source_counts(conn, config.market)
    planned_heat = sum(float(row["initial_risk"] or 0) for row in open_positions)
    selected_by_source: dict[str, int] = {}
    fingerprint_index = (
        auto_paper_gates.summarize_symbol_source_stats(conn, market=config.market)
        if config.fingerprint_block
        else {}
    )
    calibration_table = None
    if config.use_calibrated_prior:
        from scripts import expectancy_calibrator

        calibration_table = expectancy_calibrator.ledger_calibration_table(
            conn,
            market=config.market,
            horizon_days=20,
            min_samples=config.calibration_min_samples,
        )
    bench_cache: dict[str, list[dict[str, Any]]] = {}

    cutoff = _as_of(config) - timedelta(days=config.max_age_days)
    where = ["raw_score >= ?", "signal_date >= ?"]
    params: list[Any] = [config.min_score, cutoff.isoformat()]
    if config.market:
        where.append("market = ?")
        params.append(config.market.upper())

    rows = conn.execute(
        f"""SELECT *
            FROM signal_ledger
            WHERE {" AND ".join(where)}
            ORDER BY raw_score DESC, signal_date DESC""",
        params,
    ).fetchall()
    reserved_symbols = set(open_symbols)
    linked = _linked_signals(conn)

    out = []
    for row in rows:
        symbol = row["symbol"].upper()
        score = row["raw_score"]
        capacity = _open_capacity_for_score(config, score)
        signal_date = date.fromisoformat(row["signal_date"])
        source_key = _normalize_source(row["source_skill"])
        source_rule = _source_rule(row, config)
        if not _source_enabled(row, config):
            continue
        if score is None or float(score) < _source_min_score(row, config):
            continue
        if signal_date < _as_of(config) - timedelta(days=_source_max_age_days(row, config)):
            continue
        if not _entry_session_is_valid(row, config):
            continue
        if row["signal_id"] in linked:
            continue
        if symbol in reserved_symbols:
            continue
        if capacity is not None and len(reserved_symbols) >= capacity:
            continue
        max_open = _source_max_open(row, config)
        if max_open is not None and open_by_source.get(source_key, 0) >= max_open:
            continue
        max_new = _source_max_new_per_run(row, config)
        if max_new is not None and selected_by_source.get(source_key, 0) >= max_new:
            continue
        if _fingerprint_reason(conn, symbol, row["source_skill"], config, cache=fingerprint_index):
            continue
        dual = _dual_check_for_row(conn, row, config)
        if dual is not None and not dual.get("passed"):
            continue
        stock_bars = (
            _load_symbol_bars(conn, symbol, as_of=_as_of(config))
            if (
                config.enrich_features_from_bars
                or config.use_intelligence_filter
                or config.use_nvdr_filter
            )
            else []
        )
        row_mkt = str(row["market"] or config.market or "TH").upper()
        if row_mkt not in bench_cache:
            bench_cache[row_mkt] = (
                _load_benchmark_bars(conn, market=row_mkt, as_of=_as_of(config))
                if config.use_intelligence_filter
                else []
            )
        use_sec_filter = source_rule.get(
            "use_sector_filter", getattr(config, "use_sector_filter", False)
        )
        if use_sec_filter:
            min_rel = float(
                source_rule.get(
                    "min_sector_relative_return",
                    getattr(config, "min_sector_relative_return", -2.0),
                )
            )
            if not _check_sector_rs_alignment(
                conn, symbol, _as_of(config), min_rel, market=row_mkt
            ):
                continue
        intel_res = _evaluate_intelligence_for_row(
            conn, row, config, stock_bars, bench_cache[row_mkt]
        )
        if intel_res is not None and (intel_res.disqualified or not intel_res.passed):
            continue
        nvdr_res = _evaluate_nvdr_for_row(conn, row, config, stock_bars)
        if nvdr_res is not None and nvdr_res.get("is_bull_trap"):
            continue
        prices = _derive_prices(row, config, conn=conn)
        if prices is None:
            continue
        candidate = _candidate_from_prices(row, config, prices)
        if candidate is None:
            continue
        if dual is not None:
            candidate["dual_check"] = {
                "passed": dual.get("passed"),
                "reject_reasons": dual.get("reject_reasons") or [],
                "gates": dual.get("gates") or {},
            }
        cal_prior = None
        if calibration_table is not None:
            from scripts import expectancy_calibrator

            cal_prior = expectancy_calibrator.lookup_calibrated_prior(
                calibration_table,
                row["source_skill"],
                row["raw_score"],
                min_samples=config.calibration_min_samples,
            )
        trace = _decision_trace(
            conn,
            row,
            candidate,
            config,
            stock_bars=stock_bars,
            calibrated_prior=cal_prior,
            intelligence_modifier=float(intel_res.composite_modifier) if intel_res else 0.0,
            nvdr_modifier=float(nvdr_res.get("score_modifier") or 0.0) if nvdr_res else 0.0,
        )
        try:
            entry_vol_row = conn.execute(
                "SELECT volume FROM price_bar WHERE symbol=? ORDER BY date DESC LIMIT 1",
                (row["symbol"],),
            ).fetchone()
            if entry_vol_row and entry_vol_row[0]:
                trace["entry_volume"] = float(entry_vol_row[0])
        except sqlite3.OperationalError:
            pass
        candidate["decision_trace"] = trace
        candidate["decision_score"] = trace["components"]["decision_score"]
        candidate["expected_net_r"] = trace["components"]["expected_net_r"]
        if config.dynamic_decision and trace["decision"] != "open":
            continue
        if _would_exceed_heat(planned_heat, candidate["initial_risk"], config):
            continue
        out.append(candidate)
        planned_heat += candidate["initial_risk"]
        reserved_symbols.add(symbol)
        selected_by_source[source_key] = selected_by_source.get(source_key, 0) + 1
    out.sort(
        key=lambda item: (
            float(item.get("decision_score") or 0),
            float(item.get("raw_score") or 0),
            str(item.get("signal_date") or ""),
        ),
        reverse=True,
    )
    return out[: config.max_new_positions]


def explain_candidates(
    conn: sqlite3.Connection,
    config: AutoPaperConfig,
    limit: int = 20,
) -> dict[str, Any]:
    """Explain which ledger signals pass or fail the auto-paper gate.

    This is read-only and intentionally mirrors `eligible_signals` so the
    dashboard can show why promising signals were skipped without opening paper
    positions.
    """
    if auto_paper_gates.is_kill_switch_active(
        enabled=config.enabled, kill_switch=config.kill_switch
    ):
        return {
            "selected": [],
            "skipped": [
                {
                    "signal_id": None,
                    "symbol": None,
                    "reasons": ["kill_switch_active"],
                }
            ],
            "passed_before_position_limit": 0,
            "cutoff_date": (_as_of(config) - timedelta(days=config.max_age_days)).isoformat(),
            "kill_switch": True,
        }

    regime = _regime_state(config)
    cutoff = _as_of(config) - timedelta(days=config.max_age_days)
    where = []
    params: list[Any] = []
    if config.market:
        where.append("market = ?")
        params.append(config.market.upper())
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        f"""SELECT *
            FROM signal_ledger
            {where_sql}
            ORDER BY raw_score DESC, signal_date DESC
            LIMIT ?""",
        [*params, max(limit, config.max_new_positions * 3)],
    ).fetchall()
    open_positions = _open_positions(conn, config.market)
    open_symbols = {row["symbol"].upper() for row in open_positions}
    open_by_source = _open_source_counts(conn, config.market)
    planned_heat = sum(float(row["initial_risk"] or 0) for row in open_positions)
    selected_symbols: set[str] = set()
    selected_by_source: dict[str, int] = {}
    linked = _linked_signals(conn)
    fingerprint_index = (
        auto_paper_gates.summarize_symbol_source_stats(conn, market=config.market)
        if config.fingerprint_block
        else {}
    )
    calibration_table = None
    if config.use_calibrated_prior:
        from scripts import expectancy_calibrator

        calibration_table = expectancy_calibrator.ledger_calibration_table(
            conn,
            market=config.market,
            horizon_days=20,
            min_samples=config.calibration_min_samples,
        )
    bench_cache: dict[str, list[dict[str, Any]]] = {}

    passed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for row in rows:
        reasons = []
        symbol = row["symbol"].upper()
        score = row["raw_score"]
        signal_date = date.fromisoformat(row["signal_date"])
        age_days = (_as_of(config) - signal_date).days
        source_key = _normalize_source(row["source_skill"])
        source_rule = _source_rule(row, config)
        source_min_score = _source_min_score(row, config)
        source_max_age = _source_max_age_days(row, config)
        if not _source_enabled(row, config):
            reasons.append("source_disabled")
        if config.require_regime_gate and not regime.get("allow_open"):
            reasons.append(regime.get("reason") or "regime_blocks_new_entries")
        if score is None or float(score) < source_min_score:
            threshold_label = (
                f"source minimum {source_min_score:g}"
                if source_min_score != config.min_score
                else f"{config.min_score:g}"
            )
            reasons.append(f"score {score if score is not None else 'missing'} < {threshold_label}")
        source_cutoff = _as_of(config) - timedelta(days=source_max_age)
        if signal_date < source_cutoff:
            age_label = "source maximum" if source_max_age != config.max_age_days else ""
            reasons.append(
                f"age {age_days}d > {age_label + ' ' if age_label else ''}{source_max_age}d"
            )
        if not _entry_session_is_valid(row, config):
            reasons.append("market closed for new TH entries")
        if row["signal_id"] in linked:
            reasons.append("already linked to paper")
        if symbol in open_symbols:
            reasons.append("symbol already open")
        if symbol in selected_symbols:
            reasons.append("symbol already selected this run")
        capacity = _open_capacity_for_score(config, score)
        if capacity is not None and len(open_symbols) + len(selected_symbols) >= capacity:
            reasons.append(f"open capacity {capacity} reached")
        max_open = _source_max_open(row, config)
        if max_open is not None and open_by_source.get(source_key, 0) >= max_open:
            reasons.append(f"source open cap {max_open} reached")
        max_new = _source_max_new_per_run(row, config)
        if max_new is not None and selected_by_source.get(source_key, 0) >= max_new:
            reasons.append(f"source max_new_per_run {max_new} reached")
        fp_reason = _fingerprint_reason(
            conn, symbol, row["source_skill"], config, cache=fingerprint_index
        )
        if fp_reason:
            reasons.append(fp_reason)
        dual = _dual_check_for_row(conn, row, config)
        if dual is not None and not dual.get("passed"):
            reasons.extend(
                f"dual_check:{code}" for code in (dual.get("reject_reasons") or ["failed"])
            )
        base = {
            "signal_id": row["signal_id"],
            "symbol": row["symbol"],
            "market": row["market"],
            "source_skill": row["source_skill"],
            "raw_score": score,
            "signal_date": row["signal_date"],
            "age_days": age_days,
        }
        if dual is not None:
            base["dual_check"] = {
                "passed": dual.get("passed"),
                "reject_reasons": dual.get("reject_reasons") or [],
                "gates": dual.get("gates") or {},
            }
        stock_bars = (
            _load_symbol_bars(conn, symbol, as_of=_as_of(config))
            if (
                config.enrich_features_from_bars
                or config.use_intelligence_filter
                or config.use_nvdr_filter
            )
            else []
        )
        row_mkt = str(row["market"] or config.market or "TH").upper()
        if row_mkt not in bench_cache:
            bench_cache[row_mkt] = (
                _load_benchmark_bars(conn, market=row_mkt, as_of=_as_of(config))
                if config.use_intelligence_filter
                else []
            )
        use_sec_filter = source_rule.get(
            "use_sector_filter", getattr(config, "use_sector_filter", False)
        )
        if use_sec_filter:
            min_rel = float(
                source_rule.get(
                    "min_sector_relative_return",
                    getattr(config, "min_sector_relative_return", -2.0),
                )
            )
            if not _check_sector_rs_alignment(
                conn, symbol, _as_of(config), min_rel, market=row_mkt
            ):
                reasons.append("weak_sector_rs")
        intel_res = _evaluate_intelligence_for_row(
            conn, row, config, stock_bars, bench_cache[row_mkt]
        )
        if intel_res is not None and (intel_res.disqualified or not intel_res.passed):
            gate_name = str((intel_res.details or {}).get("gate") or "disqualified").lower()
            reasons.append(f"intelligence:{gate_name}")
        nvdr_res = _evaluate_nvdr_for_row(conn, row, config, stock_bars)
        if nvdr_res is not None and nvdr_res.get("is_bull_trap"):
            reasons.append("nvdr_bull_trap")
        cal_prior = None
        if calibration_table is not None:
            from scripts import expectancy_calibrator

            cal_prior = expectancy_calibrator.lookup_calibrated_prior(
                calibration_table,
                row["source_skill"],
                row["raw_score"],
                min_samples=config.calibration_min_samples,
            )
        prices = _derive_prices(row, config, conn=conn)
        candidate = _candidate_from_prices(row, config, prices) if prices else None
        trace = (
            _decision_trace(
                conn,
                row,
                candidate,
                config,
                stock_bars=stock_bars,
                calibrated_prior=cal_prior,
                intelligence_modifier=float(intel_res.composite_modifier) if intel_res else 0.0,
                nvdr_modifier=float(nvdr_res.get("score_modifier") or 0.0) if nvdr_res else 0.0,
            )
            if candidate is not None
            else None
        )
        if trace is not None:
            base["decision_trace"] = trace
            base["decision_score"] = trace["components"]["decision_score"]
            base["expected_net_r"] = trace["components"]["expected_net_r"]
        if candidate is None:
            reasons.append("missing or invalid entry/stop/target")
        elif config.dynamic_decision and trace and trace["decision"] != "open":
            reasons.extend(trace["gates"]["failed"])
        elif _would_exceed_heat(planned_heat, candidate["initial_risk"], config):
            reasons.append("portfolio heat limit reached")

        if reasons:
            skipped.append({**base, "reasons": reasons})
            continue
        if dual is not None and candidate is not None:
            candidate["dual_check"] = base.get("dual_check")
        passed.append(candidate)
        selected_symbols.add(symbol)
        selected_by_source[source_key] = selected_by_source.get(source_key, 0) + 1
        planned_heat += candidate["initial_risk"]

    selected = passed[: config.max_new_positions]
    overflow = passed[config.max_new_positions :]
    for row in overflow:
        skipped.append(
            {
                **{
                    k: row.get(k)
                    for k in (
                        "signal_id",
                        "symbol",
                        "market",
                        "source_skill",
                        "raw_score",
                        "signal_date",
                    )
                },
                "reasons": [f"ranked below max_new_positions={config.max_new_positions}"],
            }
        )

    return {
        "selected": selected,
        "skipped": skipped[:limit],
        "passed_before_position_limit": len(passed),
        "cutoff_date": cutoff.isoformat(),
        "regime": regime,
        "kill_switch": False,
    }


def replacement_review(conn: sqlite3.Connection, config: AutoPaperConfig) -> dict[str, Any]:
    """Propose, but never execute, rotations when capacity blocks a stronger signal."""
    open_positions = _open_positions(conn, config.market)
    normal_cap = config.max_open_positions
    if normal_cap is None or len(open_positions) < normal_cap:
        return {"review_required": False, "proposals": []}

    diagnostics = explain_candidates(conn, config, limit=100)
    capacity_blocked = [
        row
        for row in diagnostics["skipped"]
        if row.get("reasons")
        and all(reason.startswith("open capacity") for reason in row["reasons"])
    ]
    if not capacity_blocked:
        return {"review_required": False, "proposals": []}

    weakest = sorted(
        open_positions,
        key=lambda row: (
            float(row["source_score"] or 0),
            float(row["unrealized_r"] or 0),
            -int(row["days_held"] or 0),
        ),
    )
    proposals = []
    for blocked in capacity_blocked:
        candidate_score = float(blocked.get("raw_score") or 0)
        for position in weakest:
            position_score = float(position["source_score"] or 0)
            position_r = float(position["unrealized_r"] or 0)
            if candidate_score < position_score + config.replacement_min_score_gap:
                continue
            if position_r > config.replacement_max_unrealized_r:
                continue
            proposals.append(
                {
                    "candidate": {
                        "symbol": blocked["symbol"],
                        "source_skill": blocked["source_skill"],
                        "raw_score": candidate_score,
                        "signal_date": blocked["signal_date"],
                    },
                    "review_position": {
                        "id": position["id"],
                        "symbol": position["symbol"],
                        "source": position["source"],
                        "source_score": position_score,
                        "unrealized_r": position_r,
                        "days_held": position["days_held"] or 0,
                    },
                    "score_gap": round(candidate_score - position_score, 1),
                    "reason": "Higher-score signal is blocked by capacity while this open position remains weak.",
                }
            )
            break
    return {"review_required": bool(proposals), "proposals": proposals[:3]}


def link_signal_to_paper(
    conn: sqlite3.Connection, signal_id: str, paper_trade_id: int, mode: str = "auto"
) -> None:
    conn.execute(
        """INSERT OR REPLACE INTO signal_paper_link
           (signal_id, paper_trade_id, opened_at, mode)
           VALUES (?,?,?,?)""",
        (
            signal_id,
            paper_trade_id,
            isoformat_seconds(),
            mode,
        ),
    )
    conn.commit()


def run_auto_paper(
    conn: sqlite3.Connection,
    config: AutoPaperConfig,
    open_fn: Callable[..., dict[str, Any]] = open_position,
) -> dict[str, Any]:
    kill_active = auto_paper_gates.is_kill_switch_active(
        enabled=config.enabled, kill_switch=config.kill_switch
    )
    regime = _regime_state(config)
    if kill_active:
        return {
            "execution_mode": config.execution_mode or ("dry_run" if config.dry_run else "paper"),
            "dry_run": config.dry_run,
            "eligible": 0,
            "opened": 0,
            "candidates": [],
            "opened_links": [],
            "kill_switch": True,
            "skipped_reason": "kill_switch_active",
            "regime": regime,
            "config": {
                "market": config.market,
                "enabled": config.enabled,
                "kill_switch": config.kill_switch,
                "require_dual_check": config.require_dual_check,
                "require_regime_gate": config.require_regime_gate,
                "regime_recommendation": config.regime_recommendation,
                "execution_mode": config.execution_mode
                or ("dry_run" if config.dry_run else "paper"),
            },
        }

    candidates = eligible_signals(conn, config)
    opened = []
    for candidate in candidates:
        if config.dry_run:
            continue
        row = open_fn(
            symbol=candidate["symbol"],
            market=candidate["market"],
            shares=int(candidate["shares"]),
            entry=float(candidate["entry"]),
            stop=float(candidate["stop"]),
            target=float(candidate["target"]),
            side="long",
            source=candidate["source_skill"],
            source_score=candidate["raw_score"],
            notes=(
                "AUTO-PAPER from signal ledger "
                f"{candidate['signal_id']} | signal_date={candidate['signal_date']}"
            ),
            emotion="calm",
            transaction_cost_bps=float(candidate["transaction_cost_bps"]),
            decision_trace=candidate.get("decision_trace"),
        )
        link_signal_to_paper(conn, candidate["signal_id"], int(row["id"]))
        memory = None
        try:
            from scripts import paper_memory_bridge

            memory = paper_memory_bridge.sync_open(
                conn,
                signal_id=candidate["signal_id"],
                entry_price=float(candidate["entry"]),
                entry_date=str(candidate["signal_date"]),
                shares=int(candidate["shares"]),
            )
        except Exception as exc:  # pragma: no cover - never block paper opens
            memory = {"ok": False, "skipped": True, "reason": f"bridge_error:{exc}"}
        opened.append(
            {
                "signal_id": candidate["signal_id"],
                "paper_trade_id": row["id"],
                "memory": memory,
            }
        )

    return {
        "execution_mode": config.execution_mode or ("dry_run" if config.dry_run else "paper"),
        "dry_run": config.dry_run,
        "eligible": len(candidates),
        "opened": len(opened),
        "candidates": candidates,
        "opened_links": opened,
        "kill_switch": False,
        "regime": regime,
        "config": {
            "market": config.market,
            "min_score": config.min_score,
            "max_age_days": config.max_age_days,
            "max_new_positions": config.max_new_positions,
            "max_open_positions": config.max_open_positions,
            "high_score_override_min": config.high_score_override_min,
            "max_open_positions_with_override": config.max_open_positions_with_override,
            "shares": config.shares,
            "derive_missing_risk": config.derive_missing_risk,
            "default_stop_pct": config.default_stop_pct,
            "target_r": config.target_r,
            "transaction_cost_bps": config.transaction_cost_bps,
            "fee_model": config.fee_model,
            "account_size": config.account_size,
            "risk_per_trade_pct": config.risk_per_trade_pct,
            "effective_risk_per_trade_pct": _effective_risk_per_trade_pct(config),
            "max_position_pct": config.max_position_pct,
            "max_portfolio_heat_pct": config.max_portfolio_heat_pct,
            "board_lot_size": config.board_lot_size,
            "dynamic_decision": config.dynamic_decision,
            "min_confirmation_score": config.min_confirmation_score,
            "min_expected_net_r": config.min_expected_net_r,
            "cooldown_after_loss_days": config.cooldown_after_loss_days,
            "preserve_signal_plan": config.preserve_signal_plan,
            "enabled": config.enabled,
            "kill_switch": config.kill_switch,
            "require_dual_check": config.require_dual_check,
            "require_regime_gate": config.require_regime_gate,
            "regime_recommendation": config.regime_recommendation,
            "hold_style": config.hold_style,
            "execution_mode": config.execution_mode or ("dry_run" if config.dry_run else "paper"),
            "source_rules": config.source_rules,
            "as_of": _as_of(config).isoformat(),
        },
    }


def run_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Auto-open paper trades from signal ledger")
    parser.add_argument("--db-path", default=str(signal_ledger.DEFAULT_DB_PATH))
    parser.add_argument("--market", choices=["US", "TH"])
    parser.add_argument("--min-score", type=float, default=70.0)
    parser.add_argument("--max-age-days", type=int, default=10)
    parser.add_argument("--max-new-positions", type=int, default=3)
    parser.add_argument("--max-open-positions", type=int)
    parser.add_argument("--high-score-override-min", type=float)
    parser.add_argument("--max-open-positions-with-override", type=int)
    parser.add_argument("--shares", type=int, default=100)
    parser.add_argument("--default-stop-pct", type=float, default=8.0)
    parser.add_argument("--target-r", type=float, default=2.0)
    parser.add_argument("--as-of")
    parser.add_argument("--execute", action="store_true", help="Actually open paper positions")
    parser.add_argument(
        "--require-explicit-risk",
        action="store_true",
        help="Skip signals missing stop/target instead of deriving default risk.",
    )
    args = parser.parse_args(argv)

    config = AutoPaperConfig(
        market=args.market,
        min_score=args.min_score,
        max_age_days=args.max_age_days,
        max_new_positions=args.max_new_positions,
        max_open_positions=args.max_open_positions,
        high_score_override_min=args.high_score_override_min,
        max_open_positions_with_override=args.max_open_positions_with_override,
        shares=args.shares,
        derive_missing_risk=not args.require_explicit_risk,
        default_stop_pct=args.default_stop_pct,
        target_r=args.target_r,
        as_of=date.fromisoformat(args.as_of) if args.as_of else None,
        dry_run=not args.execute,
    )
    with signal_ledger.connect(args.db_path) as conn:
        result = run_auto_paper(conn, config)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
