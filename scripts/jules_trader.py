#!/usr/bin/env python3
"""Autonomous Trading Decision Engine for Jules AI Fund (SET Market).

Evaluates morning scout candidates, validates portfolio capacity, enforces
multi-layer circuit breakers, anti-correlation sector caps, SET tick sizes,
liquidity gates, and emits staged orders with TTL.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

PAPER_SCRIPT_DIR = PROJECT_ROOT / "skills" / "paper-trade-simulator" / "scripts"
if str(PAPER_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(PAPER_SCRIPT_DIR))

import paper_trade

import scripts.jules_fund as jf

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("jules_trader")

DB_PATH = PROJECT_ROOT / "state" / "market_cache.db"
ORDERS_DIR_TH = PROJECT_ROOT / "state" / "jules_orders"
ORDERS_DIR_US = PROJECT_ROOT / "state" / "jules_us_orders"
MISSION_JSON_TH = PROJECT_ROOT / "state" / "jules_tasks" / "today_mission.json"
MISSION_JSON_US = PROJECT_ROOT / "state" / "jules_us_tasks" / "today_mission.json"

# Backwards compatibility defaults
ORDERS_DIR = ORDERS_DIR_TH
STAGED_ORDERS_DIR = ORDERS_DIR / "staged"
PROCESSED_ORDERS_DIR = ORDERS_DIR / "processed"
QUARANTINE_ORDERS_DIR = ORDERS_DIR / "quarantine"
MISSION_JSON = MISSION_JSON_TH
LEARNINGS_YAML = PROJECT_ROOT / "state" / "jules_memory" / "learnings.yaml"
REPORTS_DIR = PROJECT_ROOT / "reports"

# Quantitative Limits & Guardrails
MAX_POSITIONS = 4
BASE_RISK_PER_TRADE_PCT = 0.010  # 1.0% portfolio risk
MAX_SINGLE_TRADE_RISK_PCT = 0.022  # 2.2% max cap
MAX_CONSECUTIVE_LOSSES = 3
COOLDOWN_DAYS = 3

# TH Limits
MIN_CASH_REQUIRED_TH = 5000.0
MAX_SLOT_BUDGET_TH = 7500.0

# US Limits ($1,000 Starting Fund)
MIN_CASH_REQUIRED_US = 50.0  # $50.0 USD minimum cash
MAX_SLOT_BUDGET_US = 250.0  # $250.0 USD max slot (1000 / 4)

# Backward-compat aliases
MIN_CASH_REQUIRED = MIN_CASH_REQUIRED_TH
MAX_SLOT_BUDGET = MAX_SLOT_BUDGET_TH

MIN_ADTV_THB = 15_000_000.0  # 15M THB minimum daily turnover
MAX_CHASE_PCT = 0.010  # 1.0% max chase limit above trigger


def get_trader_paths(market: str = "TH") -> tuple[Path, Path, Path, Path, Path]:
    market_clean = market.upper()
    if market_clean == "US":
        orders_dir = ORDERS_DIR_US
        mission_json = MISSION_JSON_US
    else:
        orders_dir = ORDERS_DIR_TH
        mission_json = MISSION_JSON_TH
    staged = orders_dir / "staged"
    processed = orders_dir / "processed"
    quarantine = orders_dir / "quarantine"
    return orders_dir, staged, processed, quarantine, mission_json


def set_tick_size(price: float) -> Decimal:
    """Return the official SET tick size for a given price."""
    if price < 2.0:
        return Decimal("0.01")
    if price < 5.0:
        return Decimal("0.02")
    if price < 10.0:
        return Decimal("0.05")
    if price < 25.0:
        return Decimal("0.10")
    if price < 100.0:
        return Decimal("0.25")
    if price < 200.0:
        return Decimal("0.50")
    if price < 400.0:
        return Decimal("1.00")
    return Decimal("2.00")


def round_to_set_tick(price: float, direction: str = "down") -> float:
    """Discretize price to a valid SET board-lot tick boundary.

    Supports 'nearest'/'round', 'floor'/'down' (stops & limit targets), and 'ceil'/'up' (entry triggers).
    """
    if price <= 0:
        return 0.0
    val = Decimal(str(round(price, 4)))
    tick = set_tick_size(float(val))
    d_clean = direction.lower()
    if d_clean in ("up", "ceil", "ceiling"):
        rounding = ROUND_CEILING
    elif d_clean in ("down", "floor"):
        rounding = ROUND_FLOOR
    elif d_clean in ("nearest", "round"):
        rounding = ROUND_HALF_UP
    else:
        raise ValueError(f"Invalid rounding direction: {direction}")
    return float((val / tick).to_integral_value(rounding=rounding) * tick)


def step_set_ticks(price: float, ticks: int) -> float:
    """Step price up or down by N valid SET ticks across price bracket boundaries."""
    if price <= 0:
        return 0.0
    current = Decimal(str(round_to_set_tick(price, "nearest")))
    direction = 1 if ticks >= 0 else -1

    for _ in range(abs(ticks)):
        if direction > 0:
            tick = set_tick_size(float(current))
            current += tick
        else:
            probe = current - Decimal("0.001")
            tick = set_tick_size(float(max(probe, Decimal("0.01"))))
            current -= tick

    return float(max(current, Decimal("0.01")).quantize(Decimal("0.01")))


def compute_breakeven_stop_th(
    entry_price: float, stop_price: float, buffer_r: float = 0.05
) -> float:
    """Compute breakeven stop level ensuring it is quantized and >= entry + 1 SET tick."""
    risk_per_share = entry_price - stop_price
    if risk_per_share <= 0:
        return round_to_set_tick(entry_price, "ceil")

    raw_be = entry_price + (buffer_r * risk_per_share)
    min_be_one_tick = step_set_ticks(entry_price, +1)
    target_be = max(raw_be, min_be_one_tick)

    return round_to_set_tick(target_be, "ceil")


def calculate_order_expiry(now_dt: datetime, market: str = "TH") -> datetime:
    """Calculate order expiration TTL.

    Ensures staged orders remain valid through the next market opening execution
    window rather than expiring after hours, on weekends, or on holidays.
    - TH: Valid at least through 11:00 ICT (04:00 UTC) or now + 45m.
    - US: Valid at least through 10:00/11:00 ET (15:00 UTC) or now + 45m.
    """
    from scripts.market_calendar import is_trading_day, next_trading_day

    now_utc = (
        now_dt.astimezone(timezone.utc)
        if now_dt.tzinfo is not None
        else now_dt.replace(tzinfo=timezone.utc)
    )
    default_expiry = now_utc + timedelta(minutes=45)
    m = market.upper()
    if m == "TH":
        cutoff_hour = 4
    elif m == "US":
        cutoff_hour = 15
    else:
        return default_expiry

    today_open_cutoff = now_utc.replace(hour=cutoff_hour, minute=0, second=0, microsecond=0)
    if is_trading_day(now_utc.date(), market=m) and now_utc < today_open_cutoff:
        return max(default_expiry, today_open_cutoff)

    nxt = next_trading_day(now_utc.date(), market=m)
    next_open_cutoff = datetime(
        nxt.year, nxt.month, nxt.day, cutoff_hour, 0, 0, tzinfo=timezone.utc
    )
    return max(default_expiry, next_open_cutoff)


def init_decision_ledger(db_path: Path | None = None) -> None:
    """Initialize SQLite decision ledger table for guaranteed idempotency."""
    if db_path is None:
        db_path = DB_PATH
    if not db_path.parent.exists():
        db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path, timeout=30.0) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS jules_decision_ledger (
                decision_date TEXT,
                market TEXT DEFAULT 'TH',
                status TEXT NOT NULL,
                symbol TEXT,
                order_id TEXT,
                decided_at TEXT NOT NULL,
                posture TEXT,
                reason TEXT NOT NULL,
                payload_json TEXT,
                PRIMARY KEY (decision_date, market)
            )"""
        )
        cursor = conn.execute("PRAGMA table_info(jules_decision_ledger)")
        cols = [r[1] for r in cursor.fetchall()]
        if "market" not in cols:
            conn.execute("ALTER TABLE jules_decision_ledger ADD COLUMN market TEXT DEFAULT 'TH'")
        conn.commit()


def check_existing_decision(
    decision_date: str, market: str = "TH", db_path: Path | None = None
) -> dict[str, Any] | None:
    """Check if an autonomous decision was already made today."""
    if db_path is None:
        db_path = DB_PATH
    if not db_path.exists():
        return None
    try:
        with sqlite3.connect(db_path, timeout=30.0) as conn:
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("PRAGMA table_info(jules_decision_ledger)")
            cols = [r[1] for r in cursor.fetchall()]
            if "market" in cols:
                row = conn.execute(
                    "SELECT * FROM jules_decision_ledger WHERE decision_date = ? AND (market = ? OR (market IS NULL AND ? = 'TH'))",
                    (decision_date, market.upper(), market.upper()),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM jules_decision_ledger WHERE decision_date = ?",
                    (decision_date,),
                ).fetchone()
            if row:
                return dict(row)
    except Exception as e:
        logger.warning("Failed to query decision ledger: %s", e)
    return None


def record_decision(
    decision_date: str,
    status: str,
    symbol: str | None,
    order_id: str | None,
    posture: str,
    reason: str,
    payload: dict[str, Any] | None = None,
    market: str = "TH",
    db_path: Path | None = None,
) -> None:
    """Record an autonomous decision to the persistent ledger."""
    if db_path is None:
        db_path = DB_PATH
    init_decision_ledger(db_path)
    now_iso = datetime.now(timezone.utc).isoformat()
    payload_str = json.dumps(payload or {})
    market_clean = market.upper()
    with sqlite3.connect(db_path, timeout=30.0) as conn:
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute(
            """INSERT OR REPLACE INTO jules_decision_ledger
               (decision_date, market, status, symbol, order_id, decided_at, posture, reason, payload_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                decision_date,
                market_clean,
                status,
                symbol,
                order_id,
                now_iso,
                posture,
                reason,
                payload_str,
            ),
        )
        conn.commit()


def check_circuit_breakers(market: str = "TH") -> tuple[bool, float, str]:
    """Check portfolio drawdown and consecutive losses.
    Returns: (is_allowed, risk_multiplier, reason)"""
    market_clean = market.upper()
    closed = paper_trade.list_positions(
        status_filter="closed", market=market_clean, portfolio="jules"
    )
    stats = paper_trade.compute_stats(market=market_clean, portfolio="jules")

    # 1. Consecutive Closed Loss Check
    consecutive_losses = 0
    # Closed trades are sorted by id/exit
    for t in reversed(closed):
        pnl = float(t.get("realized_pnl") or 0.0)
        if pnl < 0:
            consecutive_losses += 1
        else:
            break

    if consecutive_losses >= MAX_CONSECUTIVE_LOSSES:
        last_exit_str = None
        if closed:
            last_exit_str = closed[-1].get("exit_at") or closed[-1].get("last_updated")
        if last_exit_str:
            try:
                exit_dt = datetime.fromisoformat(last_exit_str.replace("Z", "+00:00"))
                if exit_dt.tzinfo is None:
                    exit_dt = exit_dt.replace(tzinfo=timezone.utc)
                now_utc = datetime.now(timezone.utc)
                if (now_utc - exit_dt).total_seconds() / 86400.0 >= COOLDOWN_DAYS:
                    return (
                        True,
                        0.75,
                        f"Cooldown expired after {consecutive_losses} losses; recovery mode (Risk mult: 0.75x)",
                    )
            except Exception as e:
                logger.debug("Failed parsing circuit breaker exit_at: %s", e)
        return (
            False,
            0.0,
            f"Halt: 3 consecutive closed losses ({consecutive_losses}). Cooldown active.",
        )

    risk_mult = 0.5 if consecutive_losses == 2 else 1.0

    # 2. High-Water Mark Drawdown Check
    initial_cap = jf.INITIAL_CAPITAL_US if market_clean == "US" else jf.INITIAL_CAPITAL
    equity = float(stats.get("total_realized_pnl") or 0.0) + initial_cap
    dd_pct = (initial_cap - equity) / initial_cap if initial_cap > 0 else 0.0

    if dd_pct >= 0.15:
        return (
            False,
            0.0,
            f"Halt: Portfolio drawdown {dd_pct * 100:.1f}% exceeds 15% emergency breaker.",
        )
    elif dd_pct >= 0.10:
        risk_mult = min(risk_mult, 0.5)

    reason = f"Normal (Consecutive losses: {consecutive_losses}, Risk mult: {risk_mult}x)"
    return True, risk_mult, reason


def _resolve_posture_market(path: Path, data: dict[str, Any]) -> str:
    """Resolve explicit market tag from an exposure posture report."""
    name_upper = path.name.upper()
    if "_TH_" in name_upper:
        return "TH"
    if "_US_" in name_upper:
        return "US"
    meta = data.get("metadata")
    meta_market = meta.get("market") if isinstance(meta, dict) else None
    return str(data.get("market") or meta_market or "").upper()


def _classify_posture_from_tv_breadth(breadth: dict[str, Any], market_clean: str) -> dict[str, Any]:
    """Derive a conservative, market-aware exposure posture from live TradingView breadth."""
    pct_50 = float(breadth.get("pct_above_sma50") or 0.0)
    pct_200 = float(breadth.get("pct_above_sma200") or pct_50)
    highs = int(breadth.get("new_52w_highs") or 0)
    lows = int(breadth.get("new_52w_lows") or 0)
    comp_score = round((pct_50 + pct_200) / 2.0, 1)
    details = (
        f"TV live ({market_clean}): {pct_50:.1f}% > SMA50, {pct_200:.1f}% > SMA200, "
        f"52W H/L {highs}/{lows}"
    )

    if pct_50 >= 50.0:
        return {
            "recommendation": "NORMAL",
            "exposure_ceiling_pct": 100.0,
            "composite_score": comp_score,
            "source": "tv_breadth_fallback",
            "details": details,
        }
    if pct_50 >= 35.0 or (pct_200 >= 50.0 and highs > lows):
        return {
            "recommendation": "REDUCE_ONLY",
            "exposure_ceiling_pct": 40.0,
            "composite_score": max(40.0, comp_score),
            "source": "tv_breadth_fallback",
            "details": details,
        }
    if pct_50 >= 25.0:
        return {
            "recommendation": "REDUCE_ONLY",
            "exposure_ceiling_pct": 25.0,
            "composite_score": comp_score,
            "source": "tv_breadth_fallback",
            "details": details,
        }
    return {
        "recommendation": "CASH_PRIORITY",
        "exposure_ceiling_pct": 15.0,
        "composite_score": comp_score,
        "source": "tv_breadth_fallback",
        "details": details,
    }


def get_latest_exposure_posture(market: str = "TH") -> dict[str, Any]:
    """Read the latest fresh market-scoped exposure posture report with live TV breadth fallback.

    Never returns NORMAL (75%) when posture reports are stale or missing — falls through to
    live TradingView breadth and fails safe to CASH_PRIORITY if breadth is also unavailable.
    """
    market_clean = market.upper()
    posture_files = sorted(REPORTS_DIR.glob("exposure_posture_*.json"), reverse=True)
    for latest_file in posture_files:
        try:
            with open(latest_file, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue

        file_market = _resolve_posture_market(latest_file, data)
        if file_market and file_market != market_clean:
            continue
        # Legacy untagged files belong to US by default unless no market tag was used in unit tests.
        if not file_market and market_clean == "TH":
            continue

        file_mtime = datetime.fromtimestamp(latest_file.stat().st_mtime, tz=timezone.utc)
        if (datetime.now(timezone.utc) - file_mtime).days > 3:
            logger.warning(
                "Latest %s posture file %s is stale (>3 days old). Falling back to live TV breadth.",
                market_clean,
                latest_file.name,
            )
            continue
        return data

    try:
        from scripts.lib import tv_client

        if market_clean == "US":
            breadth = tv_client.get_us_breadth(limit=500)
        else:
            breadth = tv_client.get_thai_breadth()
        if isinstance(breadth, dict) and breadth.get("total_stocks", 0) > 0:
            return _classify_posture_from_tv_breadth(breadth, market_clean)
    except Exception as e:
        logger.warning(
            "Failed to fetch live %s TV breadth for posture fallback: %s", market_clean, e
        )

    logger.warning(
        "No fresh %s posture file and live TV breadth unavailable. Failing safe to CASH_PRIORITY.",
        market_clean,
    )
    return {
        "recommendation": "CASH_PRIORITY",
        "exposure_ceiling_pct": 15.0,
        "composite_score": 25.0,
        "stale_fallback": True,
    }


def get_sector_momentum_mapping() -> dict[str, float]:
    """Parse latest sector heatmap to classify leading and lagging sectors."""
    mapping: dict[str, float] = {}
    heatmap_files = sorted(REPORTS_DIR.glob("thai_sector_heatmap_*.md"))
    if not heatmap_files:
        return mapping
    try:
        content = heatmap_files[-1].read_text(encoding="utf-8")
        # Leading sectors get +10.0, bottom/negative get -25.0
        for line in content.splitlines():
            if "|" in line and ("🟢" in line or "🟡" in line or "🔴" in line):
                parts = [p.strip() for p in line.split("|") if p.strip()]
                if len(parts) >= 3 and parts[0].isdigit():
                    sec_name = parts[1]
                    mom_str = parts[-1]
                    if "🟢" in mom_str:
                        mapping[sec_name] = 10.0
                    elif "🔴" in mom_str:
                        mapping[sec_name] = -25.0
                    else:
                        mapping[sec_name] = 0.0
    except Exception as e:
        logger.debug("Failed to parse sector heatmap: %s", e)
    return mapping


def calculate_volatility_sizing(
    price: float,
    stop: float,
    equity: float,
    cash: float,
    risk_mult: float = 1.0,
    market: str = "TH",
) -> tuple[int, float]:
    """Calculate volatility/risk-adjusted position size."""
    market_clean = market.upper()
    if market_clean == "US":
        price = round(price, 2)
        stop = round(stop, 2)
        risk_per_share = max(0.01, round(price - stop, 2))
        target_dollar_risk = equity * BASE_RISK_PER_TRADE_PCT * risk_mult
        raw_risk_shares = int(target_dollar_risk / risk_per_share) if risk_per_share > 0 else 0

        max_capital_for_trade = min(MAX_SLOT_BUDGET_US, cash * 0.95)
        max_cap_shares = int(max_capital_for_trade / price) if price > 0 else 0

        allowed_shares = min(raw_risk_shares, max_cap_shares)
        if allowed_shares <= 0:
            return 0, 0.0
        shares = allowed_shares
        est_cost = round(price * shares, 2)
        if est_cost > cash and price > 0:
            shares = int(cash / price)
            est_cost = round(price * shares, 2)
        return shares, est_cost

    price = round_to_set_tick(price, "up")
    stop = round_to_set_tick(stop, "down")
    risk_per_share = max(set_tick_size(price) * Decimal("2"), Decimal(str(price - stop)))
    risk_per_share_float = float(risk_per_share)

    # 1.0% portfolio risk * risk_multiplier
    target_dollar_risk = equity * BASE_RISK_PER_TRADE_PCT * risk_mult
    raw_risk_shares = (
        int(target_dollar_risk / risk_per_share_float) if risk_per_share_float > 0 else 0
    )

    # Capital constraint (max slot budget ฿7,500 or remaining cash)
    max_capital_for_trade = min(MAX_SLOT_BUDGET_TH, cash * 0.95)
    max_cap_shares = int(max_capital_for_trade / price) if price > 0 else 0

    allowed_shares = min(raw_risk_shares, max_cap_shares)
    board_lot_shares = (allowed_shares // 100) * 100
    if board_lot_shares == 0 and allowed_shares > 0:
        price_d = Decimal(str(price))
        cash_d = Decimal(str(cash))
        if (
            100 * price_d <= Decimal(str(max_capital_for_trade))
            and 100 * risk_per_share_float <= equity * MAX_SINGLE_TRADE_RISK_PCT
            and 100 * price_d * Decimal("1.002") <= cash_d
        ):
            board_lot_shares = 100

    if board_lot_shares < 100:
        return 0, 0.0

    est_cost = round(price * board_lot_shares, 2)
    if est_cost > cash and price > 0:
        board_lot_shares = (int(cash / price) // 100) * 100
        est_cost = round(price * board_lot_shares, 2)

    return board_lot_shares, est_cost


def get_symbol_history_context(
    symbol: str, market: str = "TH", db_path: Path | None = None, cooldown_days: int = COOLDOWN_DAYS
) -> dict[str, Any]:
    """Extract symbol trade history and loss cooldown status from paper_trade table."""
    empty = {
        "closed_count": 0,
        "wins": 0,
        "losses": 0,
        "sum_realized_r": 0.0,
        "avg_loss_r": -1.0,
        "cooldown_active": False,
        "last_exit_at": None,
    }
    target_db = db_path or DB_PATH
    if not target_db.exists():
        return empty
    try:
        with sqlite3.connect(target_db, timeout=10.0) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT status, realized_r, exit_at FROM paper_trade
                   WHERE symbol=? AND market=? AND status != 'open'
                   ORDER BY exit_at DESC""",
                (symbol.upper(), market.upper()),
            ).fetchall()
    except (sqlite3.OperationalError, sqlite3.DatabaseError):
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
            elapsed = (
                datetime.now(timezone.utc).date() - exit_at.astimezone(timezone.utc).date()
            ).days
            cooldown_active = elapsed <= int(cooldown_days)
        except (ValueError, TypeError):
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


def is_qualifying_reduce_only_setup(cand: dict[str, Any]) -> bool:
    """Allow DIP_BUY/PULLBACK setups and controlled High-RS CANSLIM VDU pullbacks in REDUCE_ONLY."""
    source_u = str(cand.get("source") or "").upper()
    if "DIP" in source_u or "PULLBACK" in source_u:
        return True
    if "CANSLIM" in source_u and float(cand.get("score") or 0.0) >= 70.0:
        raw = cand.get("raw_features") or cand.get("payload") or {}
        n_comp = raw.get("n_component") if isinstance(raw, dict) else None
        if isinstance(n_comp, dict) and not n_comp.get("breakout_detected"):
            dist = n_comp.get("distance_from_high_pct")
            vol_ratio = n_comp.get("volume_ratio")
            try:
                if dist is not None and -15.0 <= float(dist) <= -2.0:
                    if vol_ratio is None or float(vol_ratio) <= 1.15:
                        return True
            except (TypeError, ValueError):
                pass
    return False


def evaluate_and_select_trade(
    candidates: list[dict[str, Any]],
    open_positions: list[dict[str, Any]],
    sector_mods: dict[str, float],
    equity: float,
    cash: float,
    risk_mult: float = 1.0,
    market: str = "TH",
    allow_only_dip_buy: bool = False,
    defensive_mode: bool = False,
) -> tuple[dict[str, Any] | None, str]:
    """Filter and rank candidates according to liquidity, sector, fundamental, and risk-reward gates."""
    if not candidates:
        return None, "No candidates provided in mission"

    market_clean = market.upper()
    curr_sym = "$" if market_clean == "US" else "฿"

    # Load read-only SQLite context once (benchmark bars + empirical calibration table)
    bench_bars: list[dict[str, Any]] = []
    cal_table: dict[str, Any] | None = None
    db_conn: sqlite3.Connection | None = None
    if DB_PATH.exists():
        try:
            db_conn = sqlite3.connect(DB_PATH, timeout=10.0)
            db_conn.row_factory = sqlite3.Row
            from scripts import auto_paper as ap
            from scripts import expectancy_calibrator as ec

            bench_bars = ap._load_benchmark_bars(db_conn, market=market_clean, limit=260)
            cal_table = ec.ledger_calibration_table(
                db_conn, market=market_clean, horizon_days=20, min_samples=10
            )
        except Exception as ctx_err:
            logger.debug("Optional SQLite context load skipped: %s", ctx_err)

    try:
        return _evaluate_and_select_trade_impl(
            candidates=candidates,
            open_positions=open_positions,
            sector_mods=sector_mods,
            equity=equity,
            cash=cash,
            risk_mult=risk_mult,
            market_clean=market_clean,
            curr_sym=curr_sym,
            allow_only_dip_buy=allow_only_dip_buy,
            defensive_mode=defensive_mode,
            db_conn=db_conn,
            bench_bars=bench_bars,
            cal_table=cal_table,
        )
    finally:
        if db_conn is not None:
            try:
                db_conn.close()
            except Exception:
                pass


def _evaluate_and_select_trade_impl(
    candidates: list[dict[str, Any]],
    open_positions: list[dict[str, Any]],
    sector_mods: dict[str, float],
    equity: float,
    cash: float,
    risk_mult: float,
    market_clean: str,
    curr_sym: str,
    allow_only_dip_buy: bool,
    defensive_mode: bool,
    db_conn: sqlite3.Connection | None,
    bench_bars: list[dict[str, Any]],
    cal_table: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, str]:
    open_sectors = {
        p.get("sector") for p in open_positions if p.get("sector") and p.get("sector") != "N/A"
    }
    open_clusters = {p.get("cluster") for p in open_positions if p.get("cluster")}

    scored_candidates = []
    rejection_reasons: list[str] = []
    for cand in candidates:
        sym = cand["symbol"]
        price = float(cand.get("price") or 0.0)
        stop = float(cand.get("stop") or 0.0)
        target = float(cand.get("target") or 0.0)
        sector = cand.get("sector", "N/A")
        cluster = cand.get("cluster")
        source_name = str(cand.get("source") or "")
        is_dip = is_qualifying_reduce_only_setup(cand)

        if allow_only_dip_buy and not is_dip:
            logger.info(
                "Candidate %s rejected: REDUCE_ONLY posture allows only DIP_BUY setups (found %s)",
                sym,
                source_name,
            )
            continue

        if price <= 0 or stop <= 0 or target <= 0 or stop >= price or target <= price:
            continue

        if market_clean == "US":
            entry_tick = round(price, 2)
            stop_tick = round(stop, 2)
            target_tick = round(target, 2)
        else:
            # Discretize levels to valid SET ticks
            entry_tick = round_to_set_tick(price, "up")
            stop_tick = round_to_set_tick(stop, "down")
            target_tick = round_to_set_tick(target, "down")

        # Anti-Correlation Sector & Cluster Gate: Max 1 position per sector/cluster
        if cluster and cluster in open_clusters:
            logger.info(
                "Candidate %s rejected: cluster %s already active in portfolio", sym, cluster
            )
            continue
        if sector in open_sectors and sector not in ("N/A", "Unknown", "Volume Surge"):
            logger.info("Candidate %s rejected: sector %s already active in portfolio", sym, sector)
            continue

        # SET Spread Friction & Liquidity Gates
        if market_clean == "TH":
            tick_val = float(set_tick_size(entry_tick))
            tick_spread_pct = (tick_val / entry_tick) * 100.0
            if tick_spread_pct > 1.5:
                logger.info(
                    "Candidate %s rejected: single-tick spread %.2f%% exceeds 1.5%% friction limit",
                    sym,
                    tick_spread_pct,
                )
                continue
            cand_avg_vol = cand.get("avg_volume")
            if cand_avg_vol is not None:
                try:
                    adtv = float(cand_avg_vol) * entry_tick
                    if 0 < adtv < MIN_ADTV_THB:
                        msg = f"{sym} (ADTV ฿{adtv / 1e6:.1f}M < ฿{MIN_ADTV_THB / 1e6:.0f}M liquidity floor)"
                        logger.info("Candidate %s rejected: %s", sym, msg)
                        rejection_reasons.append(msg)
                        continue
                except (TypeError, ValueError):
                    pass
        else:
            # US Exchange Quality Gate: reject OTC / 5-letter foreign ADR tickers (e.g. HTHIY, RCRUY)
            board = str(cand.get("board") or "").strip().upper()
            if board and board not in {"NYSE", "NASDAQ", "AMEX", "ARCA", "BATS", "US"}:
                msg = f"{sym} (non-major exchange {board})"
                logger.info("Candidate %s rejected: %s", sym, msg)
                rejection_reasons.append(msg)
                continue
            if not board and len(sym) == 5 and sym.endswith(("Y", "F")):
                msg = f"{sym} (OTC foreign ADR ticker excluded)"
                logger.info("Candidate %s rejected: %s", sym, msg)
                rejection_reasons.append(msg)
                continue

        # Stop Width Sanity Gate (postmortem-calibrated, aligned with automation_config.yaml):
        # - TH DIP_BUY: 4.5% floor (avoids noise whipouts like VIH.BK/SMT.BK)
        # - TH Momentum: 5.5% floor in defensive mode else 5.0%
        # - US Swing: 5.5% floor, 8.0% max (avoids -4.5% whipouts on SHOP/ANET/HPE)
        if market_clean == "US":
            min_stop_floor = 5.5
            max_stop_cap = 8.0
        elif is_dip:
            min_stop_floor = 4.5
            max_stop_cap = 7.5
        else:
            min_stop_floor = 5.5 if defensive_mode else 5.0
            max_stop_cap = 7.5

        raw_stop_pct = ((entry_tick - stop_tick) / entry_tick) * 100.0
        if raw_stop_pct < min_stop_floor:
            # Clamp stop to floor to prevent intraday noise whipouts & fee drag
            if market_clean == "US":
                stop_tick = round(entry_tick * (1.0 - min_stop_floor / 100.0), 2)
            else:
                tick_val = float(set_tick_size(entry_tick))
                min_dist = max(entry_tick * (min_stop_floor / 100.0), tick_val * 3.0)
                stop_tick = round_to_set_tick(entry_tick - min_dist, "down")
            risk_dist = entry_tick - stop_tick
            stop_pct = (risk_dist / entry_tick) * 100.0
        else:
            risk_dist = entry_tick - stop_tick
            stop_pct = raw_stop_pct

        if stop_pct > max_stop_cap:
            logger.info(
                "Candidate %s rejected: stop width %.1f%% exceeds %.1f%% max",
                sym,
                stop_pct,
                max_stop_cap,
            )
            continue

        # Target Calculation:
        # - T1 = 1.0R partial scale-out (50%) to eliminate round-trip give-backs
        # - TH DIP_BUY: T2/final = 1.5R swing target (matches +1.20R live winners RJH/ASEFA)
        # - TH Momentum: T2/final = 1.8R SET target (avoids unreachable +11% stalls like BANPU/KCE)
        # - US Swing: T1=1.0R, T2=2.2R
        if market_clean == "TH" and is_dip:
            t1_price = round_to_set_tick(entry_tick + (risk_dist * 1.0), "down")
            t2_price = round_to_set_tick(entry_tick + (risk_dist * 1.5), "down")
            final_target = round_to_set_tick(max(t2_price, target_tick), "down")
        elif market_clean == "TH":
            t1_price = round_to_set_tick(entry_tick + (risk_dist * 1.0), "down")
            t2_price = round_to_set_tick(entry_tick + (risk_dist * 1.8), "down")
            final_target = t2_price
        else:
            t1_price = round(entry_tick + (risk_dist * 1.0), 2)
            t2_price = round(entry_tick + (risk_dist * 2.2), 2)
            final_target = max(t2_price, target_tick)

        reward_dist = final_target - entry_tick
        rr_ratio = reward_dist / risk_dist if risk_dist > 0 else 0.0
        if rr_ratio < 1.45:
            logger.info("Candidate %s rejected: R/R ratio %.2f < 1.5R", sym, rr_ratio)
            continue

        # Sector Momentum Modifier (for TH)
        sector_bonus = sector_mods.get(sector, 0.0)
        if sector_bonus < -20.0:
            logger.info("Candidate %s rejected: lagging sector %s (-25 pts penalty)", sym, sector)
            continue

        # NVDR Institutional Flow Divergence Filter (for TH)
        nvdr_bonus = 0.0
        nvdr_status = "N/A"
        if market_clean == "TH":
            try:
                from scripts.nvdr_flow_filter import analyze_nvdr_divergence

                price_chg = float(cand.get("price_change_pct") or 1.0)
                nvdr_res = analyze_nvdr_divergence(
                    sym, current_price=entry_tick, price_change_pct=price_chg
                )
                nvdr_bonus = nvdr_res.score_modifier
                nvdr_status = nvdr_res.status
                if nvdr_res.is_bull_trap:
                    logger.info(
                        "Candidate %s rejected: NVDR bull trap divergence (%s)",
                        sym,
                        nvdr_res.details,
                    )
                    continue
            except Exception as e:
                logger.debug("NVDR filter check failed for %s: %s", sym, e)

        # Free Fundamentals Quality & Earnings Contraction Gate (SEC EDGAR US / yfinance TH)
        fund_snapshot: dict[str, Any] | None = None
        fund_bonus = 0.0
        if db_conn is not None:
            try:
                from scripts import free_fundamentals as ff

                fund_snapshot = ff.get_cached_fundamentals(db_conn, sym)
            except Exception as fund_err:
                logger.debug("Fundamentals lookup skipped for %s: %s", sym, fund_err)
                fund_snapshot = None

        if fund_snapshot:
            earnings_yoy = (
                fund_snapshot.get("eps_yoy_pct")
                if fund_snapshot.get("eps_yoy_pct") is not None
                else fund_snapshot.get("net_income_yoy_pct")
            )
            if earnings_yoy is not None:
                try:
                    ey = float(earnings_yoy)
                    if ey < -15.0:
                        msg = f"{sym} (fundamental contraction YoY {ey:+.1f}% < -15.0%)"
                        logger.info("Candidate %s rejected: %s", sym, msg)
                        rejection_reasons.append(msg)
                        continue
                    if market_clean == "TH" and defensive_mode and ey < 0.0:
                        msg = f"{sym} (TH defensive gate: negative earnings YoY {ey:+.1f}%)"
                        logger.info("Candidate %s rejected: %s", sym, msg)
                        rejection_reasons.append(msg)
                        continue
                except (TypeError, ValueError):
                    pass
            try:
                q_score = float(fund_snapshot.get("quality_score") or 0.0)
                fund_bonus = max(-5.0, min(8.0, q_score))
            except (TypeError, ValueError):
                fund_bonus = 0.0

        # Load stock bars for TH defensive 20d RS gate and decision_engine enrichment
        stock_bars: list[dict[str, Any]] = []
        rs_20d: float | None = None
        if db_conn is not None:
            try:
                from scripts import auto_paper as ap

                stock_bars = ap._load_symbol_bars(db_conn, sym, limit=260)
            except Exception:
                stock_bars = []
        if len(stock_bars) >= 21 and len(bench_bars) >= 21:
            try:
                s_now = float(stock_bars[-1]["close"])
                s_past = float(stock_bars[-21]["close"])
                b_now = float(bench_bars[-1]["close"])
                b_past = float(bench_bars[-21]["close"])
                if s_past > 0 and b_past > 0:
                    s_ret = ((s_now - s_past) / s_past) * 100.0
                    b_ret = ((b_now - b_past) / b_past) * 100.0
                    rs_20d = round(s_ret - b_ret, 2)
            except (TypeError, ValueError, KeyError):
                rs_20d = None

        if market_clean == "TH" and defensive_mode and rs_20d is not None and rs_20d < 2.0:
            msg = f"{sym} (TH defensive gate: 20d RS {rs_20d:+.1f}% < +2.0% vs SET)"
            logger.info("Candidate %s rejected: %s", sym, msg)
            rejection_reasons.append(msg)
            continue

        base_score = float(cand.get("score") or 60.0)
        final_score = base_score + sector_bonus + nvdr_bonus + fund_bonus

        # Anti-Chasing Overbought RSI Filter
        rsi_val = cand.get("rsi")
        if rsi_val is None:
            m = re.search(r"RSI:\s*([\d.]+)", str(cand.get("highlights", "")))
            if m:
                try:
                    rsi_val = float(m.group(1))
                except ValueError:
                    rsi_val = None
        if rsi_val is not None:
            try:
                rsi_float = float(rsi_val)
                if rsi_float > 68.0:
                    msg = f"{sym} (RSI {rsi_float:.1f} > 68.0 overbought chase limit)"
                    logger.info("Candidate %s rejected: %s", sym, msg)
                    rejection_reasons.append(msg)
                    continue
                if "MOMENTUM" in source_name.upper() and not is_dip and rsi_float < 50.0:
                    msg = f"{sym} (RSI {rsi_float:.1f} < 50.0 weak momentum)"
                    logger.info("Candidate %s rejected: %s", sym, msg)
                    rejection_reasons.append(msg)
                    continue
            except (ValueError, TypeError):
                pass

        # Momentum Volume Quality Gate (prevent low-volume fakeouts like RCL.BK 0.8x)
        if "MOMENTUM" in source_name.upper() and not is_dip:
            vol_ratio_val = None
            vol_val = cand.get("volume")
            avg_vol_val = cand.get("avg_volume")
            try:
                if vol_val is not None and avg_vol_val is not None and float(avg_vol_val) > 0:
                    vol_ratio_val = float(vol_val) / float(avg_vol_val)
            except (ValueError, TypeError):
                vol_ratio_val = None
            if vol_ratio_val is None:
                m_vol = re.search(r"Vol:\s*([\d.]+)x", str(cand.get("highlights", "")))
                if m_vol:
                    try:
                        vol_ratio_val = float(m_vol.group(1))
                    except ValueError:
                        vol_ratio_val = None
            if vol_ratio_val is not None and vol_ratio_val < 0.95:
                msg = f"{sym} (Vol {vol_ratio_val:.2f}x < 0.95x insufficient breakout volume)"
                logger.info("Candidate %s rejected: %s", sym, msg)
                rejection_reasons.append(msg)
                continue

        # Quant Decision Engine & Bayesian Edge Gate
        trace = None
        try:
            from scripts import decision_engine

            history_ctx = get_symbol_history_context(sym, market=market_clean)
            fee_bps = 21.692 if market_clean == "TH" else 0.0

            payload_data = dict(cand.get("raw_features") or cand.get("payload") or {})
            for k in (
                "rsi",
                "rsi_weekly",
                "sma20",
                "sma50",
                "sma200",
                "volume",
                "avg_volume",
                "perf_1m",
                "perf_3m",
            ):
                if k in cand and k not in payload_data and cand[k] is not None:
                    payload_data[k] = cand[k]

            min_conf = 0.60
            eval_context: dict[str, Any] = {
                "symbol": sym,
                "market": market_clean,
                "source_skill": source_name,
                "raw_score": base_score,
                "payload": payload_data,
                "entry": entry_tick,
                "stop": stop_tick,
                "target": final_target,
                "transaction_cost_bps": fee_bps,
                "history": history_ctx,
                "cooldown_active": history_ctx.get("cooldown_active", False),
                "min_confirmation_score": min_conf,
                "min_expected_net_r": 0.05,
            }
            if len(stock_bars) >= 20:
                eval_context["bars"] = stock_bars
                eval_context["enrich_features_from_bars"] = True
            if cal_table and int(cal_table.get("total_samples") or 0) > 0:
                from scripts import expectancy_calibrator as ec

                cal_prior = ec.lookup_calibrated_prior(
                    cal_table, source_name, base_score, min_samples=10
                )
                if cal_prior is not None:
                    eval_context["calibrated_prior"] = cal_prior
                    eval_context["use_calibrated_prior"] = True
            trace = decision_engine.evaluate_signal(eval_context)
            if trace.get("decision") != "open":
                failed_gates = trace.get("gates", {}).get("failed", [])
                gate_str = (
                    ", ".join(failed_gates) if failed_gates else "Quant decision gates failed"
                )
                msg = f"{sym} ({gate_str})"
                logger.info("Candidate %s rejected by Quant decision engine: %s", sym, msg)
                rejection_reasons.append(msg)
                continue
        except Exception as e:
            logger.warning("Decision engine check error for %s: %s", sym, e)

        shares, est_cost = calculate_volatility_sizing(
            entry_tick, stop_tick, equity, cash, risk_mult, market=market_clean
        )
        min_shares = 1 if market_clean == "US" else 100
        if shares < min_shares or est_cost > cash:
            logger.info(
                "Candidate %s rejected: insufficient cash for sizing (%d shares, cost %s%.2f > %s%.2f)",
                sym,
                shares,
                curr_sym,
                est_cost,
                curr_sym,
                cash,
            )
            continue

        decision_score = (
            float(trace["components"]["decision_score"])
            if trace and "components" in trace and "decision_score" in trace["components"]
            else final_score
        )
        t2_r = round((final_target - entry_tick) / risk_dist, 2) if risk_dist > 0 else 2.0
        scored_candidates.append(
            {
                "candidate": cand,
                "symbol": sym,
                "shares": shares,
                "entry_price": entry_tick,
                "stop_price": stop_tick,
                "target_price": final_target,
                "t1_price": t1_price,
                "t2_price": t2_price,
                "rr_ratio": rr_ratio,
                "final_score": final_score,
                "decision_score": decision_score,
                "decision_trace": trace,
                "nvdr_status": nvdr_status,
                "nvdr_bonus": nvdr_bonus,
                "fundamentals": fund_snapshot,
                "rs_20d": rs_20d,
                "est_cost": est_cost,
                "sector": sector,
                "cluster": cluster,
                "target_note": f"T1: {curr_sym}{t1_price:.2f} (1.0R) | T2: {curr_sym}{final_target:.2f} ({t2_r:.1f}R)",
            }
        )

    if not scored_candidates:
        suffix = f": {'; '.join(rejection_reasons)}" if rejection_reasons else ""
        return None, f"No candidates passed all risk, sector, liquidity, and R/R gates{suffix}"

    # Sort by Quant decision score and final conviction score descending
    scored_candidates.sort(
        key=lambda x: (x.get("decision_score", x["final_score"]), x["final_score"]), reverse=True
    )
    winner = scored_candidates[0]
    reason = (
        f"Selected {winner['symbol']} (Score: {winner['final_score']:.1f}, "
        f"R/R: {winner['rr_ratio']:.2f}R, Sector: {winner['sector']})"
    )
    return winner, reason


def run_autonomous_decision(
    force: bool = False,
    dry_run: bool = False,
    market: str = "TH",
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Execute the full autonomous decision cycle for today."""
    from scripts.market_calendar import is_market_holiday, market_local_date

    market_clean = market.upper()
    curr_sym = "$" if market_clean == "US" else "฿"
    min_cash_required = MIN_CASH_REQUIRED_US if market_clean == "US" else MIN_CASH_REQUIRED_TH

    effective_now = now_dt or datetime.now(timezone.utc)
    if effective_now.tzinfo is None:
        effective_now = effective_now.replace(tzinfo=timezone.utc)

    orders_dir, staged_orders_dir, _, _, mission_json = get_trader_paths(market_clean)
    if market_clean == "TH":
        # Respect unittests patching jt.ORDERS_DIR, jt.STAGED_ORDERS_DIR, jt.MISSION_JSON
        orders_dir = ORDERS_DIR
        staged_orders_dir = STAGED_ORDERS_DIR
        mission_json = MISSION_JSON

    today_str = (
        market_local_date(effective_now, market=market_clean).isoformat()
        if now_dt is not None
        else datetime.now().strftime("%Y-%m-%d")
    )
    logger.info("=== JULES AUTONOMOUS DECISION ENGINE (%s) START: %s ===", market_clean, today_str)

    init_decision_ledger()

    # 0. Market Holiday Guard (never stage orders on named exchange holidays)
    local_d = market_local_date(effective_now, market=market_clean)
    if not force and is_market_holiday(local_d, market=market_clean):
        msg = f"{market_clean} market closed for holiday ({local_d.isoformat()}). Holding cash."
        logger.info(msg)
        if not dry_run:
            record_decision(
                today_str, "HOLD_CASH", None, None, "MARKET_HOLIDAY", msg, market=market_clean
            )
        return {"status": "HOLD_CASH", "reason": msg, "posture": "MARKET_HOLIDAY"}

    # 1. Idempotency Check (prevent duplicate order staging while allowing intraday cycles if prior pass held cash)
    if not force:
        existing = check_existing_decision(today_str, market=market_clean)
        if existing and existing.get("status") in ("ORDER_STAGED", "BLOCKED_CIRCUIT"):
            logger.info(
                "Decision for %s (%s) already recorded: %s (%s). Skipping run.",
                today_str,
                market_clean,
                existing["status"],
                existing.get("symbol") or "None",
            )
            return existing

    # 2. Portfolio Health & Capacity
    status = jf.get_jules_status(market=market_clean)
    open_pos = status["open_positions"]
    cash = float(status["cash_balance"])
    equity = float(status["equity"])
    open_count = int(status["open_count"])

    if open_count >= MAX_POSITIONS:
        msg = f"All {MAX_POSITIONS}/{MAX_POSITIONS} portfolio slots full. Holding cash."
        logger.info(msg)
        if not dry_run:
            record_decision(
                today_str, "HOLD_CASH", None, None, "PORTFOLIO_FULL", msg, market=market_clean
            )
        return {"status": "HOLD_CASH", "reason": msg}

    if cash < min_cash_required:
        msg = f"Cash balance {curr_sym}{cash:,.2f} < {curr_sym}{min_cash_required:,.2f} minimum. Holding cash."
        logger.info(msg)
        if not dry_run:
            record_decision(
                today_str, "HOLD_CASH", None, None, "INSUFFICIENT_CASH", msg, market=market_clean
            )
        return {"status": "HOLD_CASH", "reason": msg}

    # 3. Circuit Breaker Evaluation
    breaker_allowed, risk_mult, breaker_reason = check_circuit_breakers(market=market_clean)
    if not breaker_allowed:
        logger.warning("Circuit breaker triggered: %s", breaker_reason)
        if not dry_run:
            record_decision(
                today_str,
                "BLOCKED_CIRCUIT",
                None,
                None,
                "CIRCUIT_BREAKER",
                breaker_reason,
                market=market_clean,
            )
        return {"status": "BLOCKED_CIRCUIT", "reason": breaker_reason}

    # 4. Market Posture Check
    posture_data = get_latest_exposure_posture(market=market_clean)
    recom = str(posture_data.get("recommendation", "NORMAL")).upper()
    ceiling = float(posture_data.get("exposure_ceiling_pct", 75))
    participation = str(posture_data.get("participation", "NORMAL")).upper()
    comp_score = float(posture_data.get("composite_score", 50.0))

    # Severe cash priority, exposure collapse (<= 20%), or fragile/narrow REDUCE_ONLY -> Total cash lockdown
    if (
        recom == "CASH_PRIORITY"
        or ceiling <= 20.0
        or (
            recom == "REDUCE_ONLY"
            and (
                ceiling <= 25.0
                or comp_score <= 35.0
                or (participation == "NARROW" and ceiling <= 30.0)
            )
        )
    ):
        msg = f"Market posture is {recom} (Ceiling: {ceiling}%, Participation: {participation}, Score: {comp_score}). Prudence gate: holding 100% cash."
        logger.info(msg)
        if not dry_run:
            record_decision(today_str, "HOLD_CASH", None, None, recom, msg, market=market_clean)
        return {"status": "HOLD_CASH", "reason": msg}

    allow_only_dip_buy = False
    if recom == "REDUCE_ONLY":
        allow_only_dip_buy = True
        risk_mult = min(risk_mult, 0.5)  # Enforce Pilot sizing (half-risk)
        logger.info(
            "Market posture is REDUCE_ONLY. Activating Pilot DIP_BUY engine (risk_mult=0.5x)."
        )

    # 5. Load Mission Candidates
    if not mission_json.exists():
        msg = f"Mission file {mission_json} missing. Run jules_scout.py first."
        logger.warning(msg)
        return {"status": "ERROR", "reason": msg}

    with open(mission_json, encoding="utf-8") as f:
        mission = json.load(f)

    candidates = mission.get("candidates", [])
    sector_mods = get_sector_momentum_mapping() if market_clean == "TH" else {}

    # 6. Evaluate and Pick Best Setup
    th_defensive_mode = (market_clean == "TH") and (allow_only_dip_buy or comp_score < 50.0)
    winner, select_reason = evaluate_and_select_trade(
        candidates=candidates,
        open_positions=open_pos,
        sector_mods=sector_mods,
        equity=equity,
        cash=cash,
        risk_mult=risk_mult,
        market=market_clean,
        allow_only_dip_buy=allow_only_dip_buy,
        defensive_mode=th_defensive_mode,
    )

    if not winner:
        logger.info("No candidates passed selection: %s", select_reason)
        if not dry_run:
            record_decision(
                today_str, "HOLD_CASH", None, None, recom, select_reason, market=market_clean
            )
        return {"status": "HOLD_CASH", "reason": select_reason}

    # 7. Stage Valid Order
    sym = winner["symbol"]
    order_id = f"JULES-{market_clean}-{today_str.replace('-', '')}-{sym.replace('.BK', '')}"
    # Order valid for next trading day's opening window (TTL aware of market open & holidays)
    expires_dt = calculate_order_expiry(effective_now, market=market_clean)

    order_payload = {
        "order_id": order_id,
        "action": "buy",
        "symbol": sym,
        "market": market_clean,
        "shares": winner["shares"],
        "entry_price": winner["entry_price"],
        "stop_price": winner["stop_price"],
        "target_price": winner["target_price"],
        "t1_price": winner.get("t1_price"),
        "t2_price": winner.get("t2_price"),
        "max_chase_pct": MAX_CHASE_PCT,
        "created_at": effective_now.isoformat(),
        "expires_at": expires_dt.isoformat(),
        "sector": winner["sector"],
        "cluster": winner.get("cluster"),
        "target_note": winner["target_note"],
        "thesis": (
            f"Autonomous conviction buy: {winner['candidate'].get('highlights', '')} | "
            f"R/R: {winner['rr_ratio']:.2f}R | Sector/Cluster: {winner.get('cluster') or winner['sector']} | "
            f"Plan: Scale-out 50% at T1 ({curr_sym}{winner.get('t1_price', 0):.2f}, 1.0R), shift stop to BE, trail runner to T2 ({curr_sym}{winner.get('t2_price', 0):.2f}, 2.5R)"
        ),
    }
    if winner.get("decision_trace"):
        order_payload["decision_trace"] = winner["decision_trace"]

    if dry_run:
        logger.info("[DRY-RUN] Would stage order: %s", order_payload)
        return {"status": "DRY_RUN", "order": order_payload}

    orders_dir.mkdir(parents=True, exist_ok=True)
    staged_orders_dir.mkdir(parents=True, exist_ok=True)

    order_file_name = f"buy_{sym.replace('.BK', '')}.yaml"
    active_order_path = orders_dir / order_file_name
    staged_order_path = staged_orders_dir / f"{order_id}.yaml"

    import yaml

    with open(active_order_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(order_payload, f, sort_keys=False)
    with open(staged_order_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(order_payload, f, sort_keys=False)

    record_decision(
        decision_date=today_str,
        status="ORDER_STAGED",
        symbol=sym,
        order_id=order_id,
        posture=recom,
        reason=select_reason,
        payload=order_payload,
        market=market_clean,
    )

    try:
        from scripts.notify_service import notify_order_staged

        notify_order_staged(order_payload)
    except Exception as notify_err:
        logger.debug("Notification dispatch skipped or failed: %s", notify_err)

    logger.info("Successfully staged order for %s -> %s", sym, active_order_path)
    return {"status": "ORDER_STAGED", "symbol": sym, "order": order_payload}


def main():
    parser = argparse.ArgumentParser(description="Jules AI Autonomous Decision Maker")
    subparsers = parser.add_subparsers(dest="command", help="Commands")

    decide_parser = subparsers.add_parser("decide", help="Run autonomous decision cycle")
    decide_parser.add_argument(
        "--force", action="store_true", help="Bypass idempotency ledger check"
    )
    decide_parser.add_argument(
        "--dry-run", action="store_true", help="Simulate decision without writing files"
    )
    decide_parser.add_argument(
        "--market", choices=["TH", "US"], default="TH", help="Target equity market (TH or US)"
    )

    status_parser = subparsers.add_parser("status", help="Show decision ledger status")
    status_parser.add_argument(
        "--market", choices=["TH", "US"], default="TH", help="Target equity market (TH or US)"
    )

    args = parser.parse_args()

    if args.command == "decide":
        res = run_autonomous_decision(force=args.force, dry_run=args.dry_run, market=args.market)
        print(json.dumps(res, indent=2))
    elif args.command == "status":
        init_decision_ledger()
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM jules_decision_ledger WHERE market = ? ORDER BY decision_date DESC LIMIT 5",
                (args.market,),
            ).fetchall()
            for r in rows:
                print(
                    f"[{r['decision_date']} | {r['market']}] Status: {r['status']} | Symbol: {r['symbol']} | Reason: {r['reason']}"
                )
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
