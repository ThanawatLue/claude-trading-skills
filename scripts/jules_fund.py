#!/usr/bin/env python3
"""Jules AI Fund Portfolio Manager and Order Execution Engine.

Allows Jules AI to autonomously manage its virtual fund (30,000 THB starting capital),
screen candidate stocks, evaluate business models/catalysts, submit buy/sell orders,
and benchmark live against the Systematic Quant Champion.

Usage:
    python scripts/jules_fund.py status
    python scripts/jules_fund.py buy --symbol BDMS.BK --shares 1000 --thesis "Strong Q2 growth and private hospital demand"
    python scripts/jules_fund.py sell --symbol BDMS.BK --reason "Reached resistance, taking profit"
    python scripts/jules_fund.py scan
    python scripts/jules_fund.py process-orders
    python scripts/jules_fund.py arena
"""

from __future__ import annotations

import argparse
import glob
import json
import logging
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

PAPER_SCRIPT_DIR = PROJECT_ROOT / "skills" / "paper-trade-simulator" / "scripts"
if str(PAPER_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(PAPER_SCRIPT_DIR))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import paper_trade

from trading_core.clock import isoformat_seconds

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jules_fund")

DB_PATH = PROJECT_ROOT / "state" / "market_cache.db"
ORDERS_DIR_TH = PROJECT_ROOT / "state" / "jules_orders"
ORDERS_DIR_US = PROJECT_ROOT / "state" / "jules_us_orders"
ORDERS_DIR = ORDERS_DIR_TH
PROCESSED_ORDERS_DIR = ORDERS_DIR / "processed"
QUARANTINE_ORDERS_DIR = ORDERS_DIR / "quarantine"

INITIAL_CAPITAL_TH = 30000.0  # THB
INITIAL_CAPITAL_US = 1000.0  # USD
INITIAL_CAPITAL = INITIAL_CAPITAL_TH  # Backward compatibility
DEFAULT_FEE_BPS_TH = 21.692  # InnovestX cash balance fee per side (0.21692%)
DEFAULT_FEE_BPS_US = 0.0  # Zero-commission retail broker (SEC/FINRA fees applied on sell)
DEFAULT_FEE_BPS = DEFAULT_FEE_BPS_TH
MAX_OPEN_POSITIONS = 4


def get_initial_capital(market: str = "TH") -> float:
    """Return initial capital based on market."""
    return INITIAL_CAPITAL_US if market.upper() == "US" else INITIAL_CAPITAL_TH


def get_orders_dirs(market: str = "TH") -> tuple[Path, Path, Path]:
    """Return (orders_dir, processed_dir, quarantine_dir) for the given market."""
    base = ORDERS_DIR_US if market.upper() == "US" else ORDERS_DIR
    return base, base / "processed", base / "quarantine"


def calculate_us_regulatory_fees(proceeds: float, shares: int) -> float:
    """Calculate US SEC Section 31 and FINRA TAF regulatory fees on equity sales.

    - SEC Section 31: $27.80 per $1,000,000 of gross proceeds (min $0.01, rounded up to cent)
    - FINRA TAF: $0.000166 per share (min $0.01, max $8.30)
    """
    if proceeds <= 0 or shares <= 0:
        return 0.0
    import math

    sec_fee = max(0.01, math.ceil(proceeds * 0.0000278 * 100) / 100.0)
    taf_fee = min(8.30, max(0.01, round(shares * 0.000166, 2)))
    return round(sec_fee + taf_fee, 2)


def _normalize_symbol(symbol: str, market: str = "TH") -> str:
    sym = symbol.strip().upper()
    if market.upper() == "TH" and not sym.endswith(".BK"):
        sym = f"{sym}.BK"
    elif market.upper() == "US":
        sym = sym.replace(".BK", "")
    return sym


def _get_latest_price(symbol: str, market: str = "TH") -> float:
    """Fetch latest available price from local DB or yfinance fallback."""
    clean_sym = _normalize_symbol(symbol, market)
    try:
        with sqlite3.connect(DB_PATH, timeout=30.0) as conn:
            conn.execute("PRAGMA busy_timeout=5000;")
            row = conn.execute(
                "SELECT close FROM price_bar WHERE symbol=? AND close IS NOT NULL ORDER BY date DESC LIMIT 1",
                (clean_sym,),
            ).fetchone()
            if row and row[0] and float(row[0]) > 0:
                return float(row[0])
    except Exception as e:
        logger.debug("Local price lookup failed for %s: %s", clean_sym, e)

    try:
        import yfinance as yf

        ticker = yf.Ticker(clean_sym)
        hist = ticker.history(period="5d")
        if not hist.empty and "Close" in hist.columns:
            hist = hist.dropna(subset=["Close"])
        if not hist.empty and "Close" in hist.columns:
            return float(hist["Close"].iloc[-1])
    except Exception as e:
        logger.warning("yfinance lookup failed for %s: %s", clean_sym, e)

    # TradingView Screener Fallback (resilient on cloud VMs when Yahoo is blocked)
    if market == "TH":
        try:
            from scripts.lib.tv_client import get_thai_stocks

            tv_stocks = get_thai_stocks()
            clean_root = clean_sym.replace(".BK", "")
            for item in tv_stocks:
                if (
                    item.get("name") == clean_root
                    and item.get("close")
                    and float(item["close"]) > 0
                ):
                    return float(item["close"])
        except Exception as tv_err:
            logger.debug("TradingView lookup failed for %s: %s", clean_sym, tv_err)

    raise ValueError(
        f"Could not determine current market price for {clean_sym}. Please specify --entry manually."
    )


def get_jules_status(market: str = "TH") -> dict[str, Any]:
    """Calculate exact portfolio metrics for Jules AI Fund."""
    market_clean = market.upper()
    open_pos = paper_trade.list_positions(
        status_filter="open", market=market_clean, portfolio="jules"
    )
    closed_pos = paper_trade.list_positions(
        status_filter="closed", market=market_clean, portfolio="jules"
    )
    stats = paper_trade.compute_stats(market=market_clean, portfolio="jules")

    init_cap = get_initial_capital(market_clean)
    currency = "USD" if market_clean == "US" else "THB"

    realized_pnl = float(stats.get("total_realized_pnl") or 0.0)
    unrealized_pnl = float(stats.get("total_unrealized_pnl") or 0.0)
    total_open_cost = sum(
        float(r["entry_price"] * r["shares"] + (r.get("entry_cost") or 0)) for r in open_pos
    )
    cash_balance = init_cap - total_open_cost + realized_pnl
    equity = cash_balance + sum(
        float((r.get("last_price") or r["entry_price"]) * r["shares"]) for r in open_pos
    )
    net_pnl = realized_pnl + unrealized_pnl
    net_return_pct = (net_pnl / init_cap) * 100.0 if init_cap > 0 else 0.0

    return {
        "fund_name": "Jules AI Autonomous Fund",
        "market": market_clean,
        "currency": currency,
        "initial_capital": init_cap,
        "cash_balance": round(cash_balance, 2),
        "invested_capital": round(total_open_cost, 2),
        "equity": round(equity, 2),
        "net_pnl": round(net_pnl, 2),
        "net_return_pct": round(net_return_pct, 2),
        "realized_pnl": round(realized_pnl, 2),
        "unrealized_pnl": round(unrealized_pnl, 2),
        "win_rate": round(float(stats.get("win_rate") or 0.0), 3),
        "open_count": len(open_pos),
        "closed_count": len(closed_pos),
        "open_positions": open_pos,
        "closed_trades": closed_pos,
        "as_of": isoformat_seconds(),
    }


def execute_buy(
    symbol: str,
    shares: int,
    market: str = "TH",
    entry: float | None = None,
    stop: float | None = None,
    target: float | None = None,
    thesis: str | None = None,
    fee_bps: float | None = None,
    decision_trace: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a buy order for Jules AI Fund under fair competition rules."""
    market_clean = market.upper()
    if fee_bps is None:
        fee_bps = DEFAULT_FEE_BPS_US if market_clean == "US" else DEFAULT_FEE_BPS_TH

    sym = _normalize_symbol(symbol, market_clean)
    if market_clean == "TH" and shares % 100 != 0:
        raise ValueError(f"SET board lot violation: shares ({shares}) must be a multiple of 100.")

    if shares <= 0:
        raise ValueError("shares must be > 0")

    entry_price = float(entry) if entry else _get_latest_price(sym, market_clean)
    if entry_price <= 0:
        raise ValueError(f"Invalid entry price: {entry_price}")

    if stop is None:
        stop_price = round(entry_price * 0.94, 2)
    else:
        stop_price = float(stop)

    if target is None:
        risk_per_share = entry_price - stop_price
        target_price = round(entry_price + (2.2 * risk_per_share), 2)
    else:
        target_price = float(target)

    if stop_price >= entry_price:
        raise ValueError(f"Stop price ({stop_price}) must be less than entry price ({entry_price})")
    if target_price <= entry_price:
        raise ValueError(
            f"Target price ({target_price}) must be greater than entry price ({entry_price})"
        )

    status = get_jules_status(market_clean)
    if status["open_count"] >= MAX_OPEN_POSITIONS:
        raise ValueError(
            f"Risk limit reached: Jules fund already has {status['open_count']} open positions (max {MAX_OPEN_POSITIONS})."
        )

    for p in status["open_positions"]:
        if p["symbol"].upper() == sym.upper():
            raise ValueError(f"Already holding an active position in {sym}.")

    total_cost = (entry_price * shares) * (1.0 + fee_bps / 10000.0)
    currency = status.get("currency", "THB")
    if total_cost > status["cash_balance"]:
        raise ValueError(
            f"Insufficient cash: order requires {total_cost:.2f} {currency}, but available cash is {status['cash_balance']:.2f} {currency}."
        )

    base_trace = decision_trace or {}
    final_decision_trace = {
        **base_trace,
        "fund": "jules_ai",
        "market": market_clean,
        "thesis": thesis or "Fundamental and catalyst momentum thesis",
        "timestamp": isoformat_seconds(),
        "fee_bps": fee_bps,
        "entry_rule": "jules_two_tier_momentum",
        "use_scale_out": True,
        "scale_out_r": float(base_trace.get("scale_out_r", 1.0)),
        "scale_out_fraction": float(base_trace.get("scale_out_fraction", 0.5)),
        "ratchet_tiers": base_trace.get("ratchet_tiers")
        or [[0.85, -0.35], [1.15, 0.10], [2.0, 1.0]],
    }

    trade = paper_trade.open_position(
        symbol=sym,
        market=market_clean,
        shares=shares,
        entry=entry_price,
        stop=stop_price,
        target=target_price,
        side="long",
        source="jules_ai",
        source_score=85.0,
        notes=thesis,
        transaction_cost_bps=fee_bps,
        decision_trace=final_decision_trace,
        portfolio="jules",
    )
    logger.info(
        "Jules AI Fund OPENED: %s %d shares @ %.2f (Stop: %.2f, Target: %.2f)",
        sym,
        shares,
        entry_price,
        stop_price,
        target_price,
    )
    return trade


def execute_sell(
    symbol: str | None = None,
    trade_id: int | None = None,
    market: str = "TH",
    price: float | None = None,
    reason: str = "Jules take profit / risk exit",
) -> dict[str, Any]:
    """Close an active position for Jules AI Fund."""
    market_clean = market.upper()
    open_positions = paper_trade.list_positions(
        status_filter="open", market=market_clean, portfolio="jules"
    )
    target_pos = None

    if trade_id:
        target_pos = next((p for p in open_positions if p["id"] == trade_id), None)
    elif symbol:
        sym = _normalize_symbol(symbol, market_clean)
        target_pos = next((p for p in open_positions if p["symbol"].upper() == sym.upper()), None)

    if not target_pos:
        raise ValueError(
            f"No active position found in Jules fund for symbol={symbol} id={trade_id}"
        )

    exit_price = float(price) if price else _get_latest_price(target_pos["symbol"], market_clean)
    tid = target_pos["id"]

    status = "closed_manual"
    if exit_price >= target_pos["target_price"]:
        status = "closed_target"
    elif exit_price <= target_pos["stop_price"]:
        status = "closed_stop"

    closed = paper_trade.close_position(
        trade_id=tid,
        exit_price=exit_price,
        status=status,
        notes=reason,
    )
    logger.info(
        "Jules AI Fund CLOSED: %s id=%d @ %.2f (Status: %s, Realized PnL: %.2f)",
        target_pos["symbol"],
        tid,
        exit_price,
        status,
        closed.get("realized_pnl", 0),
    )

    try:
        import scripts.jules_evolver as je

        je.evolve_memory(market=market_clean)
    except Exception as e:
        logger.warning("Auto-evolution after trade close failed: %s", e)

    return closed


def process_orders_queue(
    market: str = "TH", now_dt: datetime | None = None
) -> list[dict[str, Any]]:
    """Scan and process pending order files submitted by Jules via GitHub."""
    market_clean = market.upper()
    from scripts.market_calendar import is_market_holiday, market_local_date

    effective_now = now_dt or datetime.now(timezone.utc)
    if effective_now.tzinfo is None:
        effective_now = effective_now.replace(tzinfo=timezone.utc)
    local_d = market_local_date(effective_now, market=market_clean)
    if is_market_holiday(local_d, market=market_clean):
        logger.info(
            "%s market closed for holiday (%s); deferring pending orders without quarantining.",
            market_clean,
            local_d.isoformat(),
        )
        return []

    orders_dir, processed_dir, quarantine_dir = get_orders_dirs(market_clean)
    orders_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)

    order_files = sorted(
        glob.glob(str(orders_dir / "*.yaml")) + glob.glob(str(orders_dir / "*.json"))
    )
    results = []

    curr_symbol = "$" if market_clean == "US" else "฿"

    for fpath in order_files:
        p = Path(fpath)
        if p.parent == processed_dir or p.parent == quarantine_dir:
            continue
        try:
            with open(p, encoding="utf-8") as f:
                if p.suffix == ".json":
                    data = json.load(f)
                else:
                    data = yaml.safe_load(f)

            action = data.get("action", "buy").lower()
            symbol = data.get("symbol")
            if not symbol:
                raise ValueError("Order file missing 'symbol'")

            # 1. TTL Check: Reject expired orders
            expires_at = data.get("expires_at")
            if expires_at:
                try:
                    exp_dt = datetime.fromisoformat(expires_at)
                    if exp_dt.tzinfo is None:
                        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                    if effective_now > exp_dt:
                        raise ValueError(
                            f"Order expired at {expires_at} (current time: {effective_now.isoformat()})"
                        )
                except Exception as exp_err:
                    raise ValueError(f"TTL validation failed: {exp_err}")

            # 2. Live Price Validation (Gap-Down / Opening Weakness + Upside Chase Limit)
            if action == "buy":
                max_chase_pct = float(data.get("max_chase_pct", 0.010))
                entry_ref = float(data.get("entry_price") or data.get("entry") or 0.0)
                stop_ref = float(data.get("stop_price") or data.get("stop") or 0.0)
                if entry_ref > 0:
                    curr_price = _get_latest_price(symbol, market=market_clean)
                    if stop_ref > 0 and curr_price <= stop_ref:
                        raise ValueError(
                            f"Gap-down breakdown invalidated order: price {curr_symbol}{curr_price:.2f} "
                            f"<= stop {curr_symbol}{stop_ref:.2f}"
                        )
                    if (
                        stop_ref > 0
                        and entry_ref > stop_ref
                        and (entry_ref - curr_price) > 0.50 * (entry_ref - stop_ref)
                    ):
                        raise ValueError(
                            f"Opening weakness invalidated order: price {curr_symbol}{curr_price:.2f} "
                            f"dropped >50% toward stop {curr_symbol}{stop_ref:.2f}"
                        )
                    if curr_price > entry_ref * (1.0 + max_chase_pct):
                        raise ValueError(
                            f"Chase limit exceeded: price {curr_symbol}{curr_price:.2f} is > {curr_symbol}{entry_ref * (1.0 + max_chase_pct):.2f} "
                            f"(+{max_chase_pct * 100:.1f}% above trigger {curr_symbol}{entry_ref:.2f})"
                        )

            if action == "buy":
                default_shares = 1 if market_clean == "US" else 100
                res = execute_buy(
                    symbol=symbol,
                    shares=int(data.get("shares", default_shares)),
                    market=data.get("market", market_clean),
                    entry=data.get("entry_price") or data.get("entry"),
                    stop=data.get("stop_price") or data.get("stop"),
                    target=data.get("target_price") or data.get("target"),
                    thesis=data.get("thesis") or data.get("notes"),
                    decision_trace=data.get("decision_trace"),
                )
            elif action == "sell":
                res = execute_sell(
                    symbol=symbol,
                    trade_id=data.get("trade_id") or data.get("id"),
                    market=data.get("market", market_clean),
                    price=data.get("exit_price") or data.get("price"),
                    reason=data.get("reason") or data.get("notes") or "Order executed from queue",
                )
            else:
                raise ValueError(f"Unknown order action: {action}")

            results.append({"file": p.name, "status": "executed", "result": res})
            dest = processed_dir / f"{p.stem}_{int(datetime.now().timestamp())}{p.suffix}"
            shutil.move(str(p), str(dest))
            staged_mirror = orders_dir / "staged" / p.name
            if staged_mirror.exists():
                try:
                    staged_mirror.unlink()
                except Exception:
                    pass
            try:
                from scripts.notify_service import notify_order_executed

                notify_order_executed(data, res)
            except Exception as notify_err:
                logger.debug("Notification dispatch skipped or failed: %s", notify_err)
        except Exception as e:
            logger.error("Failed to process order file %s: %s", p.name, e)
            results.append({"file": p.name, "status": "error", "error": str(e)})
            quarantine_dir.mkdir(parents=True, exist_ok=True)
            quarantine_dest = (
                quarantine_dir / f"{p.stem}_{int(datetime.now().timestamp())}{p.suffix}"
            )
            try:
                shutil.move(str(p), str(quarantine_dest))
                staged_mirror = orders_dir / "staged" / p.name
                if staged_mirror.exists():
                    try:
                        staged_mirror.unlink()
                    except Exception:
                        pass
                err_file = quarantine_dest.with_suffix(".error.json")
                err_file.write_text(
                    json.dumps(
                        {"error": str(e), "file": p.name, "timestamp": datetime.now().isoformat()}
                    )
                )
                try:
                    from scripts.notify_service import notify_order_quarantined

                    notify_order_quarantined(symbol=symbol, reason=str(e), market=market_clean)
                except Exception as notify_err:
                    logger.debug("Notification dispatch skipped or failed: %s", notify_err)
            except Exception as move_err:
                logger.error("Failed to quarantine order %s: %s", p.name, move_err)

    return results


def get_scan_candidates(limit: int = 10, market: str = "TH") -> list[dict[str, Any]]:
    """Scan latest price bars and candidate metrics to assist Jules's fundamental screening."""
    candidates = []
    if not DB_PATH.exists():
        return candidates

    try:
        with sqlite3.connect(DB_PATH, timeout=30.0) as conn:
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT symbol, date, open, high, low, close, volume
                   FROM price_bar
                   WHERE symbol LIKE '%.BK'
                   ORDER BY date DESC, volume DESC
                   LIMIT ?""",
                (limit * 3,),
            ).fetchall()

            seen = set()
            for r in rows:
                sym = r["symbol"]
                if sym in seen:
                    continue
                seen.add(sym)
                candidates.append(
                    {
                        "symbol": sym,
                        "date": r["date"],
                        "close": r["close"],
                        "volume": r["volume"],
                    }
                )
                if len(candidates) >= limit:
                    break
    except Exception as e:
        logger.error("Error fetching candidates: %s", e)

    return candidates


def main():
    parser = argparse.ArgumentParser(description="Jules AI Fund Portfolio Manager")
    sub = parser.add_subparsers(dest="cmd", required=True)

    st = sub.add_parser("status")
    st.add_argument("--market", default="TH", choices=["TH", "US"])

    b = sub.add_parser("buy")
    b.add_argument("--symbol", required=True, help="Stock ticker (e.g. BDMS.BK or AAPL)")
    b.add_argument(
        "--shares",
        type=int,
        required=True,
        help="Number of shares (SET board lot = multiple of 100 for TH; any integer >= 1 for US)",
    )
    b.add_argument("--entry", type=float, help="Entry price (auto-fetched if omitted)")
    b.add_argument("--stop", type=float, help="Stop loss price (auto 6 percent if omitted)")
    b.add_argument("--target", type=float, help="Take profit target price (auto 2.2R if omitted)")
    b.add_argument("--thesis", help="Investment thesis and catalyst justification")
    b.add_argument("--market", default="TH", choices=["TH", "US"])

    s = sub.add_parser("sell")
    s.add_argument("--symbol", help="Stock ticker to sell")
    s.add_argument("--id", type=int, help="Trade ID to close")
    s.add_argument("--price", type=float, help="Exit price (auto-fetched if omitted)")
    s.add_argument("--reason", default="Jules take profit / risk exit", help="Reason for selling")
    s.add_argument("--market", default="TH", choices=["TH", "US"])

    sc = sub.add_parser("scan")
    sc.add_argument("--limit", type=int, default=10)
    sc.add_argument("--market", default="TH", choices=["TH", "US"])

    po = sub.add_parser("process-orders")
    po.add_argument("--market", default="TH", choices=["TH", "US"])

    ar = sub.add_parser("arena")
    ar.add_argument("--market", default="TH", choices=["TH", "US"])

    br = sub.add_parser("briefing")
    br.add_argument("--market", default="TH", choices=["TH", "US"])

    ev = sub.add_parser("evolve")
    ev.add_argument("--market", default="TH", choices=["TH", "US"])

    scout_cmd = sub.add_parser("scout")
    scout_cmd.add_argument("--market", default="TH", choices=["TH", "US"])

    ms = sub.add_parser("mission")
    ms.add_argument("--market", default="TH", choices=["TH", "US"])

    args = parser.parse_args()

    if args.cmd == "status":
        print(json.dumps(get_jules_status(market=args.market), ensure_ascii=False, indent=2))
    elif args.cmd == "buy":
        out = execute_buy(
            symbol=args.symbol,
            shares=args.shares,
            market=args.market,
            entry=args.entry,
            stop=args.stop,
            target=args.target,
            thesis=args.thesis,
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.cmd == "sell":
        out = execute_sell(
            symbol=args.symbol,
            trade_id=args.id,
            market=args.market,
            price=args.price,
            reason=args.reason,
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.cmd == "scan":
        print(
            json.dumps(
                get_scan_candidates(limit=args.limit, market=args.market),
                ensure_ascii=False,
                indent=2,
            )
        )
    elif args.cmd == "process-orders":
        out = process_orders_queue(market=args.market)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.cmd == "arena":
        q_stats = paper_trade.compute_stats(market=args.market, portfolio="quant")
        j_stats = paper_trade.compute_stats(market=args.market, portfolio="jules")
        print(json.dumps({"quant": q_stats, "jules": j_stats}, ensure_ascii=False, indent=2))
    elif args.cmd == "briefing":
        import scripts.jules_evolver as je

        print(je.get_pre_trade_briefing(market=args.market))
    elif args.cmd == "evolve":
        import scripts.jules_evolver as je

        print(json.dumps(je.evolve_memory(market=args.market), ensure_ascii=False, indent=2))
    elif args.cmd == "scout":
        import scripts.jules_scout as js

        print(
            json.dumps(js.generate_today_mission(market=args.market), ensure_ascii=False, indent=2)
        )
    elif args.cmd == "mission":
        import scripts.jules_scout as js

        print(js.publish_mission_briefing(market=args.market))


if __name__ == "__main__":
    main()
