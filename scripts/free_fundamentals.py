#!/usr/bin/env python3
"""Free fundamental data fetcher (SEC EDGAR XBRL for US + yfinance quarterly for TH).

Zero paid API keys required:
- US stocks: Official SEC EDGAR Company Facts XBRL JSON (`data.sec.gov`).
- TH stocks (`.BK`) & US fallback: `yfinance` quarterly income statement.

Results persist in SQLite `fundamental_snapshot` table in `state/market_cache.db`.
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_DB_PATH = PROJECT_ROOT / "state" / "market_cache.db"
DEFAULT_CIK_CACHE = PROJECT_ROOT / "state" / "sec_cik_cache.json"
SEC_USER_AGENT = "TongTradingResearch/1.0 (local@research.dev)"
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_REVENUE_TAGS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
)
ETF_SKIP_SYMBOLS = frozenset({"SPY", "QQQ", "IWM", "DIA", "TDEX.BK"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS fundamental_snapshot (
    symbol             TEXT PRIMARY KEY,
    market             TEXT NOT NULL,
    source             TEXT NOT NULL,
    latest_period_end  TEXT,
    eps_latest         REAL,
    eps_yoy_pct        REAL,
    rev_latest         REAL,
    rev_yoy_pct        REAL,
    net_income_latest  REAL,
    net_income_yoy_pct REAL,
    eps_accelerating   INTEGER NOT NULL DEFAULT 0,
    quality_score      REAL NOT NULL DEFAULT 0.0,
    fetched_at         TEXT NOT NULL
);
"""


def _finite(val: Any) -> float | None:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _yoy_pct(latest: float | None, prior: float | None) -> float | None:
    if latest is None or prior is None:
        return None
    if prior == 0:
        return None
    if prior < 0:
        if latest > 0:
            return 100.0
        return round(((latest - prior) / abs(prior)) * 100.0, 2)
    return round(((latest - prior) / prior) * 100.0, 2)


def _compute_quality_score(
    eps_yoy: float | None,
    rev_yoy: float | None,
    ni_yoy: float | None,
    eps_accelerating: bool,
) -> float:
    """Map fundamental growth metrics into a bounded [-10.0, +10.0] modifier."""
    score = 0.0
    earnings_yoy = eps_yoy if eps_yoy is not None else ni_yoy
    if earnings_yoy is not None:
        if earnings_yoy >= 25.0:
            score += 5.0
        elif earnings_yoy >= 10.0:
            score += 2.5
        elif earnings_yoy <= -15.0:
            score -= 5.0
        elif earnings_yoy < 0.0:
            score -= 2.0

    if rev_yoy is not None:
        if rev_yoy >= 15.0:
            score += 3.0
        elif rev_yoy >= 5.0:
            score += 1.5
        elif rev_yoy <= -10.0:
            score -= 3.0
        elif rev_yoy < 0.0:
            score -= 1.0

    if eps_accelerating:
        score += 2.0

    return round(max(-10.0, min(10.0, score)), 2)


def init_fundamentals_table(db_path: Path | str = DEFAULT_DB_PATH) -> None:
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(target), timeout=30.0) as conn:
        conn.executescript(_SCHEMA)
        conn.commit()


def _extract_sec_quarters(us_gaap: Mapping[str, Any], tag: str) -> list[tuple[date, float]]:
    """Extract deduplicated single-quarter (70..115 days) facts sorted oldest->newest."""
    node = us_gaap.get(tag)
    if not isinstance(node, Mapping):
        return []
    units = node.get("units")
    if not isinstance(units, Mapping) or not units:
        return []
    preferred_unit = "USD/shares" if "EarningsPerShare" in tag else "USD"
    items = units.get(preferred_unit)
    if not isinstance(items, list):
        first_key = next(iter(units.keys()), None)
        items = units.get(first_key, []) if first_key else []

    by_end: dict[str, tuple[str, date, float]] = {}
    for entry in items:
        if not isinstance(entry, Mapping):
            continue
        form = str(entry.get("form") or "")
        if form not in ("10-Q", "10-K", "10-Q/A", "10-K/A"):
            continue
        start_s = entry.get("start")
        end_s = entry.get("end")
        val = _finite(entry.get("val"))
        if not start_s or not end_s or val is None:
            continue
        try:
            start_d = date.fromisoformat(str(start_s)[:10])
            end_d = date.fromisoformat(str(end_s)[:10])
        except ValueError:
            continue
        dur = (end_d - start_d).days
        if not (70 <= dur <= 115):
            continue
        end_key = end_d.isoformat()
        filed = str(entry.get("filed") or "")
        existing = by_end.get(end_key)
        if existing is None or filed >= existing[0]:
            by_end[end_key] = (filed, end_d, val)

    return sorted(((v[1], v[2]) for v in by_end.values()), key=lambda pair: pair[0])


def _series_yoy(
    series: list[tuple[date, float]], idx: int = -1
) -> tuple[float | None, float | None]:
    if not series or abs(idx) > len(series):
        return None, None
    cur_d, cur_v = series[idx]
    for prev_d, prev_v in reversed(series[: len(series) + idx]):
        diff = (cur_d - prev_d).days
        if 335 <= diff <= 395:
            return cur_v, _yoy_pct(cur_v, prev_v)
    return cur_v, None


def parse_sec_companyfacts(symbol: str, facts_json: Mapping[str, Any]) -> dict[str, Any] | None:
    """Parse SEC EDGAR companyfacts JSON into a normalized fundamental snapshot."""
    us_gaap = (facts_json.get("facts") or {}).get("us-gaap")
    if not isinstance(us_gaap, Mapping):
        return None

    eps_series = _extract_sec_quarters(us_gaap, "EarningsPerShareDiluted")
    if not eps_series:
        eps_series = _extract_sec_quarters(us_gaap, "EarningsPerShareBasic")

    rev_series: list[tuple[date, float]] = []
    for tag in SEC_REVENUE_TAGS:
        cand = _extract_sec_quarters(us_gaap, tag)
        if cand and (not rev_series or cand[-1][0] > rev_series[-1][0]):
            rev_series = cand

    ni_series = _extract_sec_quarters(us_gaap, "NetIncomeLoss")

    if not eps_series and not rev_series and not ni_series:
        return None

    latest_dates = [s[-1][0] for s in (eps_series, rev_series, ni_series) if s]
    latest_period_end = max(latest_dates).isoformat()

    eps_latest, eps_yoy = _series_yoy(eps_series, -1)
    _, eps_prev_yoy = _series_yoy(eps_series, -2) if len(eps_series) >= 2 else (None, None)
    rev_latest, rev_yoy = _series_yoy(rev_series, -1)
    ni_latest, ni_yoy = _series_yoy(ni_series, -1)

    eps_accel = bool(
        eps_yoy is not None
        and eps_prev_yoy is not None
        and eps_yoy > 0.0
        and eps_yoy > eps_prev_yoy
    )
    quality_score = _compute_quality_score(eps_yoy, rev_yoy, ni_yoy, eps_accel)

    return {
        "symbol": symbol.upper().strip(),
        "market": "US",
        "source": "sec_edgar",
        "latest_period_end": latest_period_end,
        "eps_latest": round(eps_latest, 4) if eps_latest is not None else None,
        "eps_yoy_pct": eps_yoy,
        "rev_latest": round(rev_latest, 2) if rev_latest is not None else None,
        "rev_yoy_pct": rev_yoy,
        "net_income_latest": round(ni_latest, 2) if ni_latest is not None else None,
        "net_income_yoy_pct": ni_yoy,
        "eps_accelerating": int(eps_accel),
        "quality_score": quality_score,
    }


def load_sec_cik_map(
    cache_path: Path = DEFAULT_CIK_CACHE,
    *,
    ttl_days: int = 30,
    fetcher: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Load ticker -> 10-digit zero-padded CIK mapping with local JSON cache."""
    raw: dict[str, Any] | None = None
    if cache_path.exists():
        mtime = datetime.fromtimestamp(cache_path.stat().st_mtime, tz=timezone.utc)
        if datetime.now(timezone.utc) - mtime <= timedelta(days=ttl_days):
            try:
                raw = json.loads(cache_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                raw = None

    if raw is None:
        if fetcher is not None:
            raw = fetcher()
        else:
            import requests

            resp = requests.get(
                SEC_TICKERS_URL,
                headers={"User-Agent": SEC_USER_AGENT},
                timeout=20,
            )
            resp.raise_for_status()
            raw = resp.json()
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    cik_map: dict[str, str] = {}
    for entry in raw.values():
        if not isinstance(entry, Mapping):
            continue
        tick = str(entry.get("ticker") or "").upper().strip()
        cik_num = entry.get("cik_str")
        if tick and cik_num is not None:
            cik = str(cik_num).zfill(10)
            cik_map[tick] = cik
            if "-" in tick:
                cik_map[tick.replace("-", ".")] = cik
    return cik_map


def fetch_sec_edgar_fundamentals(
    symbol: str,
    *,
    cik_map: Mapping[str, str] | None = None,
    http_get: Callable[..., Any] | None = None,
) -> dict[str, Any] | None:
    """Fetch and parse US quarterly fundamentals from SEC EDGAR XBRL."""
    sym = symbol.upper().strip()
    mapping = cik_map if cik_map is not None else load_sec_cik_map()
    cik = mapping.get(sym) or mapping.get(sym.replace(".", "-"))
    if not cik:
        return None
    url = SEC_COMPANYFACTS_URL.format(cik=cik)
    if http_get is not None:
        resp = http_get(url, headers={"User-Agent": SEC_USER_AGENT}, timeout=20)
    else:
        import requests

        resp = requests.get(url, headers={"User-Agent": SEC_USER_AGENT}, timeout=20)
    if getattr(resp, "status_code", 200) != 200:
        return None
    return parse_sec_companyfacts(sym, resp.json())


def _extract_yf_row_series(df: Any, row_names: tuple[str, ...]) -> list[tuple[date, float]]:
    if df is None or getattr(df, "empty", True):
        return []
    matched_name = next((r for r in row_names if r in df.index), None)
    if matched_name is None:
        return []
    out: list[tuple[date, float]] = []
    for col in df.columns:
        val = _finite(df.loc[matched_name, col])
        if val is None:
            continue
        try:
            col_d = date.fromisoformat(str(col)[:10])
        except ValueError:
            continue
        out.append((col_d, val))
    return sorted(out, key=lambda pair: pair[0])


def parse_yfinance_quarterly_income(
    symbol: str,
    market: str,
    q_income_df: Any,
) -> dict[str, Any] | None:
    """Parse yfinance quarterly_income_stmt DataFrame into normalized snapshot."""
    if q_income_df is None or getattr(q_income_df, "empty", True):
        return None
    rev_series = _extract_yf_row_series(q_income_df, ("Total Revenue", "Operating Revenue"))
    ni_series = _extract_yf_row_series(
        q_income_df, ("Net Income", "Net Income Common Stockholders")
    )
    eps_series = _extract_yf_row_series(q_income_df, ("Diluted EPS", "Basic EPS"))
    if not rev_series and not ni_series and not eps_series:
        return None

    latest_dates = [s[-1][0] for s in (eps_series, rev_series, ni_series) if s]
    latest_period_end = max(latest_dates).isoformat()

    eps_latest, eps_yoy = _series_yoy(eps_series, -1)
    _, eps_prev_yoy = _series_yoy(eps_series, -2) if len(eps_series) >= 2 else (None, None)
    rev_latest, rev_yoy = _series_yoy(rev_series, -1)
    ni_latest, ni_yoy = _series_yoy(ni_series, -1)

    eps_accel = bool(
        eps_yoy is not None
        and eps_prev_yoy is not None
        and eps_yoy > 0.0
        and eps_yoy > eps_prev_yoy
    )
    quality_score = _compute_quality_score(eps_yoy, rev_yoy, ni_yoy, eps_accel)

    return {
        "symbol": symbol.upper().strip(),
        "market": market.upper(),
        "source": "yfinance",
        "latest_period_end": latest_period_end,
        "eps_latest": round(eps_latest, 4) if eps_latest is not None else None,
        "eps_yoy_pct": eps_yoy,
        "rev_latest": round(rev_latest, 2) if rev_latest is not None else None,
        "rev_yoy_pct": rev_yoy,
        "net_income_latest": round(ni_latest, 2) if ni_latest is not None else None,
        "net_income_yoy_pct": ni_yoy,
        "eps_accelerating": int(eps_accel),
        "quality_score": quality_score,
    }


def fetch_yfinance_fundamentals(symbol: str, market: str = "TH") -> dict[str, Any] | None:
    """Fetch quarterly fundamentals using yfinance (free fallback for TH and US)."""
    import yfinance as yf

    sym = symbol.upper().strip()
    yf_sym = sym if (sym.endswith(".BK") or sym.startswith("^")) else sym.replace(".", "-")
    ticker = yf.Ticker(yf_sym)
    return parse_yfinance_quarterly_income(sym, market, ticker.quarterly_income_stmt)


def upsert_fundamentals(
    records: Sequence[Mapping[str, Any]],
    db_path: Path | str = DEFAULT_DB_PATH,
) -> int:
    if not records:
        return 0
    init_fundamentals_table(db_path)
    now_str = datetime.now(timezone.utc).isoformat()
    inserted = 0
    with sqlite3.connect(str(db_path), timeout=30.0) as conn:
        for r in records:
            sym = str(r.get("symbol") or "").upper().strip()
            if not sym:
                continue
            conn.execute(
                """INSERT OR REPLACE INTO fundamental_snapshot (
                    symbol, market, source, latest_period_end,
                    eps_latest, eps_yoy_pct, rev_latest, rev_yoy_pct,
                    net_income_latest, net_income_yoy_pct,
                    eps_accelerating, quality_score, fetched_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    sym,
                    str(r.get("market") or ("TH" if sym.endswith(".BK") else "US")).upper(),
                    str(r.get("source") or "unknown"),
                    r.get("latest_period_end"),
                    r.get("eps_latest"),
                    r.get("eps_yoy_pct"),
                    r.get("rev_latest"),
                    r.get("rev_yoy_pct"),
                    r.get("net_income_latest"),
                    r.get("net_income_yoy_pct"),
                    int(r.get("eps_accelerating") or 0),
                    float(r.get("quality_score") or 0.0),
                    now_str,
                ),
            )
            inserted += 1
        conn.commit()
    return inserted


def get_cached_fundamentals(
    conn: sqlite3.Connection | None,
    symbol: str,
) -> dict[str, Any] | None:
    """Return cached fundamental snapshot row dict or None if unavailable."""
    if conn is None:
        return None
    sym = symbol.upper().strip()
    candidates = list(dict.fromkeys([sym, sym.replace(".BK", ""), f"{sym}.BK"]))
    placeholders = ",".join("?" for _ in candidates)
    try:
        cur = conn.execute(
            f"""SELECT symbol, market, source, latest_period_end,
                       eps_latest, eps_yoy_pct, rev_latest, rev_yoy_pct,
                       net_income_latest, net_income_yoy_pct,
                       eps_accelerating, quality_score, fetched_at
                FROM fundamental_snapshot
                WHERE UPPER(symbol) IN ({placeholders})
                LIMIT 1""",
            candidates,
        )
        row = cur.fetchone()
    except sqlite3.OperationalError:
        return None
    if row is None:
        return None
    cols = [d[0] for d in cur.description]
    return dict(zip(cols, row))


def refresh_fundamentals(
    db_path: Path | str,
    symbols: Sequence[str],
    *,
    market: str | None = None,
    max_symbols: int = 30,
) -> dict[str, Any]:
    """Fetch and persist free fundamentals (SEC EDGAR for US, yfinance for TH)."""
    init_fundamentals_table(db_path)
    candidates = [
        str(s).upper().strip()
        for s in symbols
        if str(s).strip()
        and not str(s).strip().startswith("^")
        and str(s).upper().strip() not in ETF_SKIP_SYMBOLS
    ][: max(0, max_symbols)]

    need_sec = any(not s.endswith(".BK") for s in candidates)
    cik_map: dict[str, str] = {}
    if need_sec:
        try:
            cik_map = load_sec_cik_map()
        except Exception:
            cik_map = {}

    records: list[dict[str, Any]] = []
    sec_ok = 0
    yf_ok = 0
    failed = 0

    for sym in candidates:
        mkt = (market or ("TH" if sym.endswith(".BK") else "US")).upper()
        rec = None
        try:
            if mkt == "US" and not sym.endswith(".BK"):
                if cik_map:
                    rec = fetch_sec_edgar_fundamentals(sym, cik_map=cik_map)
                    time.sleep(0.15)  # Respect SEC fair-access <= 10 req/sec
                if rec is None:
                    rec = fetch_yfinance_fundamentals(sym, market="US")
            else:
                rec = fetch_yfinance_fundamentals(sym, market="TH")
        except Exception:
            rec = None

        if rec is None:
            failed += 1
            continue
        records.append(rec)
        if rec["source"] == "sec_edgar":
            sec_ok += 1
        else:
            yf_ok += 1

    upserted = upsert_fundamentals(records, db_path=db_path)
    return {
        "requested": len(candidates),
        "upserted": upserted,
        "sec_edgar": sec_ok,
        "yfinance": yf_ok,
        "failed": failed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Free Fundamentals Fetcher (SEC EDGAR + yfinance)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check")
    p_check.add_argument("symbol")
    p_check.add_argument("--market", choices=["US", "TH"])

    p_ref = sub.add_parser("refresh")
    p_ref.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    p_ref.add_argument("--market", choices=["US", "TH"])
    p_ref.add_argument("--max-symbols", type=int, default=30)

    args = parser.parse_args(argv)
    if args.cmd == "check":
        sym = args.symbol.upper().strip()
        mkt = (args.market or ("TH" if sym.endswith(".BK") else "US")).upper()
        rec = (
            fetch_sec_edgar_fundamentals(sym)
            if mkt == "US"
            else fetch_yfinance_fundamentals(sym, market="TH")
        )
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0 if rec is not None else 1

    from scripts import refresh_market_data, signal_ledger

    with signal_ledger.connect(args.db_path) as conn:
        syms = refresh_market_data.collect_target_symbols(conn, market=args.market)
    res = refresh_fundamentals(args.db_path, syms, market=args.market, max_symbols=args.max_symbols)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
