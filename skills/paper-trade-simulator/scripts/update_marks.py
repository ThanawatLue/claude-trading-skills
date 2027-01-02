#!/usr/bin/env python3
"""Update mark-to-market prices for all open paper positions.

For each open position:
1. Fetch latest price from yfinance
2. Update last_price, last_updated, unrealized_pnl, unrealized_r
3. Track MAE (worst price) and MFE (best price) since entry
4. If price crossed stop → auto-close with status=closed_stop
5. If price crossed target → auto-close with status=closed_target
"""

from __future__ import annotations

import json
import logging
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

sys.path.insert(0, str(Path(__file__).parent))
from paper_trade import (  # noqa: E402
    STATUS_CLOSED_FAKEOUT,
    STATUS_CLOSED_INVALIDATED,
    STATUS_CLOSED_RATCHET,
    STATUS_CLOSED_STALLED,
    STATUS_CLOSED_STOP,
    STATUS_CLOSED_TARGET,
    STATUS_CLOSED_TIME,
    STATUS_OPEN,
    _db,
    _now_iso,
    _row_to_dict,
    close_position,
    record_mark,
    scale_out_position,
)

# Backward-compatible patch target for older tests and callers. The active DB
# connection still comes from paper_trade._db(), which reads paper_trade.DB_PATH.
DB_PATH = None
PROJECT_ROOT = Path(__file__).resolve().parents[3]
AUTOMATION_CONFIG = PROJECT_ROOT / "state" / "automation_config.yaml"
INVALIDATING_STATES = frozenset({"Damaged", "Invalid", "Overextended"})
SETUP_AWARE_SOURCES = frozenset(
    {"vcp-screener", "vcp", "thai-swing-dip", "thai-swing-momentum", "thai-swing"}
)
DEFAULT_SOURCE_RULES = {
    "thai-swing-dip": {
        "take_profit_r": 2.2,
        "max_hold_days": 15,
        "time_stop_min_r": -0.5,
        "velocity_stall_days": 8,
        "velocity_min_mfe_r": 0.3,
        "early_fakeout_enabled": True,
        "early_fakeout_vol_ratio": 0.40,
        "early_fakeout_max_mfe_r": 0.20,
    },
    "thai-swing-momentum": {
        "take_profit_r": 2.2,
        "max_hold_days": 15,
        "time_stop_min_r": -0.5,
        "velocity_stall_days": 8,
        "velocity_min_mfe_r": 0.3,
        "early_fakeout_enabled": True,
        "early_fakeout_vol_ratio": 0.40,
        "early_fakeout_max_mfe_r": 0.20,
    },
    "thai-stock-screener": {
        "take_profit_r": 2.2,
        "max_hold_days": 15,
        "time_stop_min_r": -0.5,
        "velocity_stall_days": 8,
        "velocity_min_mfe_r": 0.3,
        "early_fakeout_enabled": True,
        "early_fakeout_vol_ratio": 0.40,
        "early_fakeout_max_mfe_r": 0.20,
    },
    "vcp-screener": {
        "take_profit_r": 2.2,
        "max_hold_days": 15,
        "time_stop_min_r": -0.5,
        "velocity_stall_days": 8,
        "velocity_min_mfe_r": 0.3,
        "profit_lock_days": 5,
        "profit_lock_min_r": 0.5,
        "profit_lock_stop_r": 0.25,
        "early_fakeout_enabled": True,
        "early_fakeout_vol_ratio": 0.40,
        "early_fakeout_max_mfe_r": 0.20,
        "market_overrides": {
            "US": {"max_hold_days": 10},
        },
    },
    "vcp": {
        "take_profit_r": 2.2,
        "max_hold_days": 15,
        "time_stop_min_r": -0.5,
        "velocity_stall_days": 8,
        "velocity_min_mfe_r": 0.3,
        "early_fakeout_enabled": True,
        "early_fakeout_vol_ratio": 0.40,
        "early_fakeout_max_mfe_r": 0.20,
    },
    "canslim-screener": {
        "take_profit_r": 2.2,
        "max_hold_days": 15,
        "time_stop_min_r": -0.5,
        "velocity_stall_days": 8,
        "velocity_min_mfe_r": 0.3,
        "early_fakeout_enabled": True,
        "early_fakeout_vol_ratio": 0.40,
        "early_fakeout_max_mfe_r": 0.20,
    },
    "jules_ai": {
        "use_scale_out": True,
        "scale_out_r": 1.0,
        "scale_out_fraction": 0.5,
        "take_profit_r": 2.5,
        "max_hold_days": 12,
        "time_stop_min_r": -0.5,
        "velocity_stall_days": 8,
        "velocity_min_mfe_r": 0.3,
        "profit_lock_days": 5,
        "profit_lock_min_r": 0.5,
        "profit_lock_stop_r": 0.25,
        "early_fakeout_enabled": True,
        "early_fakeout_vol_ratio": 0.40,
        "early_fakeout_max_mfe_r": 0.20,
        "ratchet_tiers": [
            [0.85, -0.35],
            [1.15, 0.10],
            [2.0, 1.0],
        ],
        "market_overrides": {
            "US": {"max_hold_days": 10},
        },
    },
}


def _load_exit_rules() -> dict[str, dict[str, float]]:
    rules = {k: dict(v) for k, v in DEFAULT_SOURCE_RULES.items()}
    if not AUTOMATION_CONFIG.exists():
        return rules
    try:
        import yaml

        config = yaml.safe_load(AUTOMATION_CONFIG.read_text(encoding="utf-8")) or {}
    except Exception as e:
        print(f"  warning: could not load exit rules: {e}", file=sys.stderr)
        return rules

    auto_paper = config.get("auto_paper") or {}
    for source, values in (auto_paper.get("source_rules") or {}).items():
        if isinstance(values, dict):
            rules.setdefault(source, {}).update(values)
    for source, values in (config.get("paper_exit_rules") or {}).items():
        if isinstance(values, dict):
            rules.setdefault(source, {}).update(values)
    return rules


def _rule_for_source(
    source: str | None,
    rules: dict[str, dict],
    market: str | None = None,
) -> dict:
    key = (source or "").strip().lower()
    base = dict(rules.get(key, {}))
    if market:
        overrides = base.get("market_overrides")
        mkt_key = market.strip().upper()
        if isinstance(overrides, dict) and isinstance(overrides.get(mkt_key), dict):
            base.update(overrides[mkt_key])
    return base


def _execution_state_for_open(conn: sqlite3.Connection, trade_id: int) -> str | None:
    """Read latest linked signal payload execution_state when available."""
    try:
        row = conn.execute(
            """SELECT s.payload_json
               FROM signal_paper_link l
               JOIN signal_ledger s ON s.signal_id = l.signal_id
               WHERE l.paper_trade_id = ?""",
            (trade_id,),
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    if not row or not row[0]:
        return None
    try:
        payload = json.loads(row[0])
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    state = payload.get("execution_state") or payload.get("consolidation_state")
    if state:
        return str(state)
    raw = payload.get("raw_provenance")
    if isinstance(raw, dict):
        nested = raw.get("execution_state") or raw.get("consolidation_state")
        if nested:
            return str(nested)
    return None


def _maybe_invalidate_setup(row: sqlite3.Row, price: float) -> dict | None:
    source = (row["source"] or "").strip().lower()
    if source not in SETUP_AWARE_SOURCES:
        return None
    with _db() as conn:
        state = _execution_state_for_open(conn, int(row["id"]))
    if not state or state not in INVALIDATING_STATES:
        return None
    close_position(
        row["id"],
        price,
        status=STATUS_CLOSED_INVALIDATED,
        notes=f"Auto-closed: setup invalidated ({state})",
    )
    return {
        "id": row["id"],
        "symbol": row["symbol"],
        "action": "auto_closed_invalidated",
        "exit_price": price,
        "state": state,
    }


def _fetch_quote(symbol: str) -> dict[str, float] | None:
    """Get latest close price and volume via yfinance. Returns None on failure."""
    try:
        import yfinance as yf

        yf_sym = symbol
        # Yahoo Finance requires hyphens for US share classes (e.g. PBR.A -> PBR-A, BRK.B -> BRK-B)
        if not yf_sym.endswith(".BK") and "." in yf_sym:
            yf_sym = yf_sym.replace(".", "-")

        t = yf.Ticker(yf_sym)
        h = t.history(period="5d")
        if h.empty:
            return None
        h = h.dropna(subset=["Close"])
        if h.empty:
            return None
        vol = (
            float(h["Volume"].iloc[-1])
            if ("Volume" in h.columns and not h["Volume"].empty)
            else 0.0
        )
        return {
            "price": float(h["Close"].iloc[-1]),
            "volume": vol,
        }
    except Exception as e:
        print(f"  fetch error for {symbol}: {e}", file=sys.stderr)
        return None


def _fetch_price(symbol: str) -> float | None:
    """Get latest close price via yfinance. Returns None on failure."""
    quote = _fetch_quote(symbol)
    return quote["price"] if quote else None


def update_one(
    row: sqlite3.Row,
    price: float,
    source_rules: dict[str, dict[str, float]] | None = None,
    volume: float | None = None,
) -> dict:
    """Update marks for one open position; auto-close if stop/target crossed."""
    source_rules = source_rules or DEFAULT_SOURCE_RULES
    invalidated = _maybe_invalidate_setup(row, price)
    if invalidated is not None:
        return invalidated

    observed_at = _now_iso()
    record_mark(row["id"], price, observed_at)
    side = row["side"]
    entry = row["entry_price"]
    shares = row["shares"]
    initial_risk = float(row["initial_risk"] or 0)
    risk_per_share = (
        (initial_risk / shares)
        if (shares > 0 and initial_risk > 0)
        else abs(entry - float(row["stop_price"]))
    )
    initial_stop = (entry - risk_per_share) if side == "long" else (entry + risk_per_share)

    if side == "long":
        pnl = (price - entry) * shares
    else:
        pnl = (entry - price) * shares

    r_mult = pnl / (risk_per_share * shares) if (risk_per_share > 0 and shares > 0) else 0
    new_mae = min(row["mae"] or price, price) if side == "long" else max(row["mae"] or price, price)
    new_mfe = max(row["mfe"] or price, price) if side == "long" else min(row["mfe"] or price, price)
    mfe_gain = (new_mfe - entry) if side == "long" else (entry - new_mfe)
    mfe_r = (mfe_gain / risk_per_share) if risk_per_share > 0 else 0.0

    days = (
        datetime.fromisoformat(_now_iso()).replace(tzinfo=None)
        - datetime.fromisoformat(row["entry_at"]).replace(tzinfo=None)
    ).days
    market_key = row["market"] if "market" in row.keys() else None
    rule = _rule_for_source(row["source"], source_rules, market=market_key)
    take_profit_r = rule.get("take_profit_r")
    max_hold_days = rule.get("max_hold_days")
    time_stop_min_r = float(rule.get("time_stop_min_r", 0.0))
    trade_dict = _row_to_dict(row)
    trace = trade_dict.get("decision_trace") or {}
    ratchet_tiers = (
        trace.get("ratchet_tiers")
        if isinstance(trace, dict) and trace.get("ratchet_tiers")
        else rule.get("ratchet_tiers")
    )
    trail_after_r = rule.get("trail_after_r")
    trail_stop_r = rule.get("trail_stop_r")

    # Native Scale-out check (if enabled and not yet completed)
    use_scale_out = bool(
        trace.get("use_scale_out")
        if (isinstance(trace, dict) and "use_scale_out" in trace)
        else rule.get("use_scale_out", False)
    )
    scale_info = trace.get("scale_out") if isinstance(trace, dict) else {}
    scaled_out = bool(scale_info.get("completed")) if isinstance(scale_info, dict) else False
    scale_out_result = None

    stop_price = float(row["stop_price"])
    if use_scale_out and not scaled_out and risk_per_share > 0:
        scale_out_r = float(
            trace.get("scale_out_r")
            if (isinstance(trace, dict) and trace.get("scale_out_r") is not None)
            else rule.get("scale_out_r", 1.5)
        )
        scale_fraction = float(
            trace.get("scale_out_fraction")
            if (isinstance(trace, dict) and trace.get("scale_out_fraction") is not None)
            else rule.get("scale_out_fraction", 0.5)
        )
        if side == "long":
            t1_price = entry + (risk_per_share * scale_out_r)
            hit_t1 = price >= t1_price or mfe_r >= scale_out_r or r_mult >= scale_out_r
        else:
            t1_price = entry - (risk_per_share * scale_out_r)
            hit_t1 = price <= t1_price or mfe_r >= scale_out_r or r_mult >= scale_out_r

        if hit_t1:
            scale_price = t1_price if (side == "long" and price >= t1_price) else price
            scale_out_result = scale_out_position(
                int(row["id"]),
                price=scale_price,
                fraction=scale_fraction,
                notes=f"TP1 reached at {scale_out_r:g}R",
            )
            stop_price = float(scale_out_result.get("new_stop", stop_price))
            scaled_out = True
            try:
                from scripts.notify_service import notify_scale_out

                market_val = row["market"] if "market" in row.keys() else "TH"
                notify_scale_out(
                    symbol=row["symbol"],
                    shares_closed=int(scale_out_result.get("shares_closed", 0)),
                    total_shares=int(row["shares"]),
                    scale_price=scale_price,
                    pnl=float(scale_out_result.get("scale_pnl") or 0.0),
                    new_stop=stop_price,
                    market=market_val,
                )
            except Exception as notify_err:
                logger.debug("Scale out notification skipped: %s", notify_err)

    # Multi-tier MFE Ratchet or classic trail_after_r
    is_th_market = (row["market"] == "TH" if "market" in row.keys() else False) or str(
        row["symbol"]
    ).upper().endswith(".BK")
    if ratchet_tiers and risk_per_share > 0:
        for tier in sorted(ratchet_tiers, key=lambda x: float(x[0])):
            trigger_r, lock_r = float(tier[0]), float(tier[1])
            if mfe_r >= trigger_r or r_mult >= trigger_r:
                if side == "long":
                    candidate_stop = entry + (risk_per_share * lock_r)
                    if is_th_market:
                        try:
                            sys.path.insert(0, str(PROJECT_ROOT))
                            from scripts import jules_trader as jt

                            candidate_stop = jt.round_to_set_tick(
                                candidate_stop, "ceil" if lock_r >= 0 else "floor"
                            )
                            if 0.0 <= lock_r <= 0.10:
                                candidate_stop = max(candidate_stop, jt.step_set_ticks(entry, +1))
                        except Exception:
                            pass
                    if candidate_stop > stop_price:
                        stop_price = candidate_stop
                else:
                    candidate_stop = entry - (risk_per_share * lock_r)
                    if candidate_stop < stop_price:
                        stop_price = candidate_stop
        if round(stop_price, 4) != round(float(row["stop_price"]), 4):
            with _db() as conn:
                conn.execute(
                    "UPDATE paper_trade SET stop_price=? WHERE id=?",
                    (round(stop_price, 4), row["id"]),
                )
    elif (
        trail_after_r is not None
        and risk_per_share > 0
        and (r_mult >= float(trail_after_r) or mfe_r >= float(trail_after_r))
    ):
        trail_level = float(trail_stop_r if trail_stop_r is not None else 0.0)
        if side == "long":
            new_stop = entry + (risk_per_share * trail_level)
            if new_stop > stop_price:
                stop_price = new_stop
                with _db() as conn:
                    conn.execute(
                        "UPDATE paper_trade SET stop_price=? WHERE id=?",
                        (round(stop_price, 4), row["id"]),
                    )
        else:
            new_stop = entry - (risk_per_share * trail_level)
            if new_stop < stop_price:
                stop_price = new_stop
                with _db() as conn:
                    conn.execute(
                        "UPDATE paper_trade SET stop_price=? WHERE id=?",
                        (round(stop_price, 4), row["id"]),
                    )

    # Day-N Profit-Lock Trail (prevent profitable swing trades from round-tripping to stops)
    profit_lock_days = rule.get("profit_lock_days")
    if profit_lock_days is not None and risk_per_share > 0 and days >= int(profit_lock_days):
        profit_lock_min_r = float(rule.get("profit_lock_min_r", 0.5))
        profit_lock_stop_r = float(rule.get("profit_lock_stop_r", 0.25))
        if r_mult >= profit_lock_min_r:
            if side == "long":
                lock_stop = entry + (risk_per_share * profit_lock_stop_r)
                if is_th_market:
                    try:
                        sys.path.insert(0, str(PROJECT_ROOT))
                        from scripts import jules_trader as jt

                        lock_stop = jt.round_to_set_tick(lock_stop, "ceil")
                        if profit_lock_stop_r >= 0:
                            lock_stop = max(lock_stop, jt.step_set_ticks(entry, +1))
                    except Exception:
                        pass
                if lock_stop > stop_price:
                    stop_price = lock_stop
                    with _db() as conn:
                        conn.execute(
                            "UPDATE paper_trade SET stop_price=? WHERE id=?",
                            (round(stop_price, 4), row["id"]),
                        )
            else:
                lock_stop = entry - (risk_per_share * profit_lock_stop_r)
                if lock_stop < stop_price:
                    stop_price = lock_stop
                    with _db() as conn:
                        conn.execute(
                            "UPDATE paper_trade SET stop_price=? WHERE id=?",
                            (round(stop_price, 4), row["id"]),
                        )

    # Early Fakeout / Volume Collapse check (Day 1 or 2)
    early_fakeout_enabled = bool(rule.get("early_fakeout_enabled", True))
    hit_early_fakeout = False
    if early_fakeout_enabled and days in (1, 2) and risk_per_share > 0:
        fakeout_vol_ratio = float(rule.get("early_fakeout_vol_ratio", 0.40))
        fakeout_max_mfe_r = float(rule.get("early_fakeout_max_mfe_r", 0.20))
        entry_vol = float(trace.get("entry_volume") or 0.0)
        if entry_vol <= 0:
            entry_date = str(row["entry_at"])[:10]
            with _db() as conn:
                try:
                    vol_row = conn.execute(
                        "SELECT volume FROM price_bar WHERE symbol=? AND date <= ? ORDER BY date DESC LIMIT 1",
                        (row["symbol"], entry_date),
                    ).fetchone()
                    if vol_row and vol_row[0]:
                        entry_vol = float(vol_row[0])
                except sqlite3.OperationalError:
                    pass
        curr_vol = float(volume if volume is not None else 0.0)
        if entry_vol > 0 and curr_vol > 0:
            vol_ratio = curr_vol / entry_vol
            if vol_ratio < fakeout_vol_ratio and r_mult < 0.0 and mfe_r < fakeout_max_mfe_r:
                hit_early_fakeout = True

    # Velocity Stall check (cut dead/stalled trades after N days without forward progress)
    velocity_stall_days = rule.get("velocity_stall_days")
    hit_velocity_stall = False
    if velocity_stall_days is not None and risk_per_share > 0:
        stall_days = int(velocity_stall_days)
        min_mfe_r = float(rule.get("velocity_min_mfe_r", 0.30))
        if days >= stall_days and mfe_r < min_mfe_r and r_mult <= 0.0:
            hit_velocity_stall = True

    short_target_price = None
    hit_short_target = False
    if take_profit_r is not None and risk_per_share > 0:
        if side == "long":
            short_target_price = entry + (risk_per_share * float(take_profit_r))
            hit_short_target = price >= short_target_price
        else:
            short_target_price = entry - (risk_per_share * float(take_profit_r))
            hit_short_target = price <= short_target_price
    hit_time_stop = (
        max_hold_days is not None and days >= int(max_hold_days) and r_mult < time_stop_min_r
    )

    # Auto-close cases (priority: stop > target > early_fakeout > velocity > time)
    if side == "long":
        hit_stop = price <= stop_price
        hit_target = price >= row["target_price"]
    else:
        hit_stop = price >= stop_price
        hit_target = price <= row["target_price"]

    if hit_stop:
        is_ratcheted = (
            (stop_price > initial_stop + 1e-4)
            if side == "long"
            else (stop_price < initial_stop - 1e-4)
        )
        status = STATUS_CLOSED_RATCHET if is_ratcheted else STATUS_CLOSED_STOP
        action = "auto_closed_ratchet" if is_ratcheted else "auto_closed_stop"
        note_type = "ratcheted stop" if is_ratcheted else "stop"
        close_position(
            row["id"],
            stop_price,
            status=status,
            notes=f"Auto-closed: price {price:.2f} crossed {note_type} {stop_price:.2f} (mfe: {mfe_r:.2f}R)",
        )
        return {
            "id": row["id"],
            "symbol": row["symbol"],
            "action": action,
            "exit_price": stop_price,
            "r": round(r_mult, 2),
            "mfe_r": round(mfe_r, 2),
            "ratcheted": is_ratcheted,
        }
    if hit_target:
        close_position(
            row["id"],
            row["target_price"],
            status=STATUS_CLOSED_TARGET,
            notes=f"Auto-closed: price {price:.2f} hit target {row['target_price']:.2f}",
        )
        return {
            "id": row["id"],
            "symbol": row["symbol"],
            "action": "auto_closed_target",
            "exit_price": row["target_price"],
            "r": round(r_mult, 2),
            "mfe_r": round(mfe_r, 2),
        }
    if hit_short_target and short_target_price is not None:
        close_position(
            row["id"],
            short_target_price,
            status=STATUS_CLOSED_TARGET,
            notes=(
                f"Auto-closed: short profit target {take_profit_r:g}R reached at price {price:.2f}"
            ),
        )
        return {
            "id": row["id"],
            "symbol": row["symbol"],
            "action": "auto_closed_short_target",
            "exit_price": round(short_target_price, 4),
            "r": float(take_profit_r),
            "mfe_r": round(mfe_r, 2),
        }
    if hit_early_fakeout:
        close_position(
            row["id"],
            price,
            status=STATUS_CLOSED_FAKEOUT,
            notes=(
                f"Auto-closed: early fakeout volume collapse on day {days}; "
                f"vol ratio {curr_vol / entry_vol:.2f} < {fakeout_vol_ratio:.2f}, current R {r_mult:.2f}R"
            ),
        )
        return {
            "id": row["id"],
            "symbol": row["symbol"],
            "action": "auto_closed_fakeout",
            "exit_price": price,
            "r": round(r_mult, 2),
            "mfe_r": round(mfe_r, 2),
            "days": days,
        }
    if hit_velocity_stall:
        close_position(
            row["id"],
            price,
            status=STATUS_CLOSED_STALLED,
            notes=(
                f"Auto-closed: velocity stall after {days}d; "
                f"peak MFE {mfe_r:.2f}R < {rule.get('velocity_min_mfe_r', 0.30):.2f}R, current R {r_mult:.2f}R"
            ),
        )
        return {
            "id": row["id"],
            "symbol": row["symbol"],
            "action": "auto_closed_stalled",
            "exit_price": price,
            "r": round(r_mult, 2),
            "mfe_r": round(mfe_r, 2),
            "days": days,
        }
    if hit_time_stop:
        close_position(
            row["id"],
            price,
            status=STATUS_CLOSED_TIME,
            notes=(
                f"Auto-closed: time stop after {days}d; "
                f"current R {r_mult:.2f} < required {time_stop_min_r:.2f}R"
            ),
        )
        return {
            "id": row["id"],
            "symbol": row["symbol"],
            "action": "auto_closed_time",
            "exit_price": price,
            "r": round(r_mult, 2),
            "mfe_r": round(mfe_r, 2),
            "days": days,
        }

    # Otherwise just update marks
    with _db() as conn:
        conn.execute(
            """UPDATE paper_trade
               SET last_price=?, last_updated=?, unrealized_pnl=?, unrealized_r=?,
                   mae=?, mfe=?, days_held=?
               WHERE id=?""",
            (price, _now_iso(), pnl, r_mult, new_mae, new_mfe, days, row["id"]),
        )
    ret = {
        "id": row["id"],
        "symbol": row["symbol"],
        "action": "marked",
        "price": price,
        "pnl": round(pnl, 2),
        "r": round(r_mult, 2),
    }
    if scale_out_result:
        ret["scale_out"] = scale_out_result
    return ret


def update_all() -> list[dict]:
    with _db() as conn:
        opens = conn.execute("SELECT * FROM paper_trade WHERE status=?", (STATUS_OPEN,)).fetchall()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat(timespec="seconds")
        recent_closed = conn.execute(
            "SELECT * FROM paper_trade WHERE status != ? AND exit_at >= ?",
            (STATUS_OPEN, cutoff),
        ).fetchall()
    tracked = list(opens) + list(recent_closed)
    if not tracked:
        return []

    # Group by symbol to dedupe fetches
    unique_symbols = sorted({r["symbol"] for r in tracked})
    prices: dict[str, float | None] = {}
    volumes: dict[str, float] = {}
    for sym in unique_symbols:
        # Check if _fetch_price was patched or custom
        p = _fetch_price(sym)
        prices[sym] = p
        if p is not None:
            try:
                q = _fetch_quote(sym)
                volumes[sym] = q.get("volume", 0.0) if isinstance(q, dict) else 0.0
            except Exception:
                volumes[sym] = 0.0
        else:
            volumes[sym] = 0.0

    # TradingView fallback for Thai stocks (.BK) and US stocks
    fetch_failures = [sym for sym in unique_symbols if prices[sym] is None]
    thai_failures = [sym for sym in fetch_failures if sym.upper().endswith(".BK")]
    us_failures = [sym for sym in fetch_failures if not sym.upper().endswith(".BK")]

    if thai_failures or us_failures:
        try:
            if "tv_client" in sys.modules:
                tv_client = sys.modules["tv_client"]
            else:
                try:
                    from scripts.lib import tv_client
                except ImportError:
                    import tv_client

            if tv_client.is_available():
                if thai_failures:
                    print(
                        f"Attempting TradingView fallback for Thai stocks: {thai_failures}",
                        file=sys.stderr,
                    )
                    stocks = tv_client.get_thai_stocks()
                    if isinstance(stocks, list):
                        tv_prices = {
                            s["symbol"].upper(): (
                                s.get("price") if s.get("price") is not None else s.get("close")
                            )
                            for s in stocks
                            if isinstance(s, dict) and "symbol" in s
                        }
                        for sym in thai_failures:
                            val = tv_prices.get(sym.upper())
                            if val is not None:
                                prices[sym] = float(val)
                                if sym in fetch_failures:
                                    fetch_failures.remove(sym)
                                print(
                                    f"  Successfully fetched TV fallback price for {sym}: {prices[sym]}",
                                    file=sys.stderr,
                                )

                if us_failures and hasattr(tv_client, "get_us_stocks"):
                    print(
                        f"Attempting TradingView fallback for US stocks: {us_failures}",
                        file=sys.stderr,
                    )
                    try:
                        us_stocks = tv_client.get_us_stocks()
                        if isinstance(us_stocks, list):
                            us_tv_prices = {
                                s["symbol"].upper(): (
                                    s.get("price") if s.get("price") is not None else s.get("close")
                                )
                                for s in us_stocks
                                if isinstance(s, dict) and "symbol" in s
                            }
                            for sym in list(us_failures):
                                val = us_tv_prices.get(sym.upper())
                                if val is not None:
                                    prices[sym] = float(val)
                                    if sym in fetch_failures:
                                        fetch_failures.remove(sym)
                                    print(
                                        f"  Successfully fetched TV fallback price for US {sym}: {prices[sym]}",
                                        file=sys.stderr,
                                    )
                    except Exception as e_us:
                        print(f"  TradingView US fallback failed: {e_us}", file=sys.stderr)
            else:
                print(
                    "  TradingView screener is not available (is_available() returned False)",
                    file=sys.stderr,
                )
        except ImportError:
            logging.warning("tv_client not found. TradingView fallback is disabled.")
        except Exception as e:
            print(f"  TradingView fallback failed: {e}", file=sys.stderr)

    # SQLite market_cache.db fallback for ANY remaining symbols in fetch_failures (both US and TH)
    remaining_failures = [sym for sym in fetch_failures if prices[sym] is None]
    if remaining_failures:
        cache_paths = [
            PROJECT_ROOT / "state" / "market_cache" / "market_cache.db",
            PROJECT_ROOT / "state" / "market_cache.db",
        ]
        db_file = next((p for p in cache_paths if p.exists()), None)
        if db_file:
            try:
                with sqlite3.connect(db_file, timeout=10.0) as conn:
                    for sym in list(remaining_failures):
                        row = conn.execute(
                            "SELECT close FROM price_bar WHERE symbol = ? ORDER BY date DESC LIMIT 1",
                            (sym,),
                        ).fetchone()
                        if not row and sym.upper().endswith(".BK"):
                            row = conn.execute(
                                "SELECT close FROM price_bar WHERE symbol = ? ORDER BY date DESC LIMIT 1",
                                (sym[:-3],),
                            ).fetchone()
                        if row and row[0] is not None and float(row[0]) > 0:
                            prices[sym] = float(row[0])
                            if sym in fetch_failures:
                                fetch_failures.remove(sym)
                            print(
                                f"  Successfully fetched market_cache.db fallback price for {sym}: {prices[sym]}",
                                file=sys.stderr,
                            )
            except Exception as e_db:
                logger.debug("Failed to query market_cache.db for fallback prices: %s", e_db)

    source_rules = _load_exit_rules()
    results = []
    close_action_status = {
        "auto_closed_stop": STATUS_CLOSED_STOP,
        "auto_closed_ratchet": STATUS_CLOSED_RATCHET,
        "auto_closed_target": STATUS_CLOSED_TARGET,
        "auto_closed_short_target": STATUS_CLOSED_TARGET,
        "auto_closed_stalled": STATUS_CLOSED_STALLED,
        "auto_closed_time": STATUS_CLOSED_TIME,
        "auto_closed_invalidated": STATUS_CLOSED_INVALIDATED,
        "auto_closed_fakeout": STATUS_CLOSED_FAKEOUT,
    }
    for row in opens:
        price = prices.get(row["symbol"])
        if price is None:
            # Handle delisted / permanently unquotable zombie positions once past max_hold_days
            now_dt = datetime.fromisoformat(_now_iso().replace("Z", "+00:00")).replace(tzinfo=None)
            entry_dt = datetime.fromisoformat(str(row["entry_at"]).replace("Z", "+00:00")).replace(
                tzinfo=None
            )
            last_upd_raw = row["last_updated"] or row["entry_at"]
            last_upd_dt = datetime.fromisoformat(str(last_upd_raw).replace("Z", "+00:00")).replace(
                tzinfo=None
            )
            days_since_entry = (now_dt - entry_dt).days
            stale_mark_days = (now_dt - last_upd_dt).days
            market_key = row["market"] if "market" in row.keys() else None
            rule = _rule_for_source(row["source"], source_rules, market=market_key)
            max_hold_days = int(rule.get("max_hold_days") or 15)
            if days_since_entry >= max_hold_days and stale_mark_days >= 5:
                fallback_price = float(row["last_price"] or row["entry_price"])
                close_position(
                    row["id"],
                    fallback_price,
                    status=STATUS_CLOSED_TIME,
                    notes=(
                        f"Auto-closed: delisted/stale quote freeze after {days_since_entry}d "
                        f"(no quote for {stale_mark_days}d)"
                    ),
                )
                stale_res = {
                    "id": row["id"],
                    "symbol": row["symbol"],
                    "action": "auto_closed_time",
                    "exit_price": fallback_price,
                }
                try:
                    sys.path.insert(0, str(PROJECT_ROOT))
                    from scripts import paper_memory_bridge

                    with _db() as conn:
                        stale_res["memory"] = paper_memory_bridge.sync_close(
                            conn,
                            paper_trade_id=int(row["id"]),
                            exit_price=fallback_price,
                            exit_date=_now_iso()[:10],
                            paper_status=STATUS_CLOSED_TIME,
                        )
                except Exception as exc:  # pragma: no cover - never block marks
                    stale_res["memory"] = {
                        "ok": False,
                        "skipped": True,
                        "reason": f"bridge_error:{exc}",
                    }
                results.append(stale_res)
                continue
            results.append({"id": row["id"], "symbol": row["symbol"], "action": "fetch_failed"})
            continue
        vol = volumes.get(row["symbol"])
        result = update_one(row, price, source_rules, volume=vol)
        status = close_action_status.get(result.get("action") or "")
        if status and result.get("exit_price") is not None:
            try:
                sys.path.insert(0, str(PROJECT_ROOT))
                from scripts import paper_memory_bridge

                with _db() as conn:
                    memory = paper_memory_bridge.sync_close(
                        conn,
                        paper_trade_id=int(row["id"]),
                        exit_price=float(result["exit_price"]),
                        exit_date=_now_iso()[:10],
                        paper_status=status,
                    )
                result["memory"] = memory
            except Exception as exc:  # pragma: no cover - never block marks
                result["memory"] = {
                    "ok": False,
                    "skipped": True,
                    "reason": f"bridge_error:{exc}",
                }
        results.append(result)

    # Keep collecting post-exit observations for the +1/+3/+5 session
    # fingerprint analysis. This never changes a closed trade.
    for row in recent_closed:
        price = prices.get(row["symbol"])
        if price is None:
            continue
        record_mark(row["id"], price)
        results.append(
            {"id": row["id"], "symbol": row["symbol"], "action": "forward_marked", "price": price}
        )
    return results


def main():
    print(f"Updating marks at {_now_iso()}...")
    out = update_all()
    print(json.dumps(out, indent=2))
    # Summary
    counts = {}
    for r in out:
        counts[r["action"]] = counts.get(r["action"], 0) + 1
    print(f"\nSummary: {counts}")


if __name__ == "__main__":
    main()
