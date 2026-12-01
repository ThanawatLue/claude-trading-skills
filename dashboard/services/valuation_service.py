"""Valuation metrics service: Forward P/E, 5-Year P/E Bands, and S&P 500 Shiller CAPE."""

from __future__ import annotations

import io
import json
import math
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

PROJECT_ROOT = Path(__file__).resolve().parents[2]
VALUATION_CACHE_DIR = PROJECT_ROOT / "state" / "valuation_cache"
CAPE_CACHE_PATH = VALUATION_CACHE_DIR / "cape_cache.json"

SHILLER_HOME_URL = "https://shillerdata.com/"
SHILLER_FALLBACK_URLS = (
    "https://img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/downloads/249997aa-1eef-4237-93ec-2d319f7881ab/ie_data.xls",
    "http://www.econ.yale.edu/~shiller/data/ie_data.xls",
)
CAPE_CACHE_TTL_SEC = 24 * 3600
STOCK_CACHE_TTL_SEC = 12 * 3600


def parse_shiller_date(val: Any) -> str | None:
    """Convert Shiller numeric YYYY.MM (where 2026.1 == Oct 2026) to YYYY-MM-01."""
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f < 1800 or f > 2200:
        return None
    year = int(f)
    # Shiller encodes month as two decimal digits: .01..12 -> .1 means .10 (October)
    month = int(round((f - year) * 100))
    if month < 1 or month > 12:
        return None
    return f"{year:04d}-{month:02d}-01"


def _safe_float(val: Any) -> float | None:
    try:
        if val is None or val == "":
            return None
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _resolve_shiller_xls_url() -> list[str]:
    """Discover the latest ie_data.xls URL from shillerdata.com with fallbacks."""
    urls: list[str] = []
    try:
        from bs4 import BeautifulSoup

        resp = requests.get(
            SHILLER_HOME_URL,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
        if resp.ok:
            soup = BeautifulSoup(resp.text, "lxml")
            for a in soup.find_all("a"):
                href = a.get("href") or ""
                if "ie_data.xls" in href.lower():
                    if href.startswith("//"):
                        href = "https:" + href
                    elif href.startswith("/"):
                        href = "https://shillerdata.com" + href
                    urls.append(href)
    except Exception:
        pass
    for fb in SHILLER_FALLBACK_URLS:
        if fb not in urls:
            urls.append(fb)
    return urls


def _fetch_shiller_dataframe() -> pd.DataFrame:
    """Download and parse Shiller ie_data.xls Data sheet."""
    last_err: Exception | None = None
    for url in _resolve_shiller_xls_url():
        try:
            resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
            if not resp.ok:
                continue
            df = pd.read_excel(
                io.BytesIO(resp.content), sheet_name="Data", skiprows=7, engine="xlrd"
            )
            if "CAPE" in df.columns and "Date" in df.columns:
                valid_cnt = df["CAPE"].dropna().shape[0]
                if valid_cnt > 100:
                    return df
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Failed to fetch Shiller CAPE dataset: {last_err}")


def _classify_cape_zone(cape: float) -> tuple[str, str]:
    if cape < 18.0:
        return "CHEAP", "มูลค่าตลาด US ถูกกว่าค่าเฉลี่ยระยะยาว (โซนน่าทยอยสะสม)"
    if cape < 25.0:
        return "FAIR", "มูลค่าตลาด US อยู่ในระดับสมเหตุสมผล (ซื้อตามสัญญาณเทคนิคได้)"
    if cape < 32.0:
        return "ELEVATED", "มูลค่าตลาด US เริ่มตึงตัว (เน้นคัดหุ้นเติบโต/คุม Stop เข้ม)"
    return "EXPENSIVE", "มูลค่าตลาด US แพงเชิงประวัติศาสตร์ (>32x) ระวังแรงขาย/ปรับฐาน"


def get_market_cape_trend(
    *,
    months: int = 120,
    allow_network: bool = True,
) -> dict[str, Any]:
    """Return S&P 500 Shiller CAPE monthly trend and historical percentile stats."""
    months = max(12, min(int(months or 120), 1800))
    now_ts = time.time()

    # 1. Check file cache
    cached_payload: dict[str, Any] | None = None
    if CAPE_CACHE_PATH.exists():
        try:
            raw_cache = json.loads(CAPE_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw_cache, dict) and raw_cache.get("series"):
                age = now_ts - float(raw_cache.get("cached_at", 0.0))
                if age < CAPE_CACHE_TTL_SEC or not allow_network:
                    cached_payload = raw_cache
        except Exception:
            cached_payload = None

    if cached_payload is not None:
        out = dict(cached_payload)
        out["series"] = list(cached_payload["series"][-months:])
        return out

    if not allow_network:
        return {"ok": False, "error": "CAPE cache unavailable and network disabled", "series": []}

    df = _fetch_shiller_dataframe()
    series: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        iso_date = parse_shiller_date(row.get("Date"))
        cape_val = _safe_float(row.get("CAPE"))
        sp_val = _safe_float(row.get("P"))
        if not iso_date or cape_val is None or cape_val <= 0:
            continue
        series.append(
            {
                "time": iso_date,
                "value": round(cape_val, 2),
                "sp500": round(sp_val, 2) if sp_val is not None else None,
            }
        )

    if not series:
        return {"ok": False, "error": "No valid CAPE rows parsed", "series": []}

    capes = [pt["value"] for pt in series]
    current_cape = capes[-1]
    all_time_mean = round(statistics.mean(capes), 2)
    all_time_median = round(statistics.median(capes), 2)
    percentile = round(sum(1 for x in capes if x <= current_cape) / len(capes) * 100.0, 1)
    zone, guidance = _classify_cape_zone(current_cape)

    payload = {
        "ok": True,
        "source": "Yale / Shiller (shillerdata.com)",
        "as_of": series[-1]["time"],
        "cached_at": now_ts,
        "updated_iso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "current_cape": current_cape,
        "all_time_mean": all_time_mean,
        "all_time_median": all_time_median,
        "percentile": percentile,
        "zone": zone,
        "guidance": guidance,
        "total_months": len(series),
        "series": series,
    }

    try:
        CAPE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CAPE_CACHE_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    out = dict(payload)
    out["series"] = series[-months:]
    return out


def _normalize_yf_symbol(symbol: str) -> str:
    sym = symbol.strip().upper()
    if not sym.endswith(".BK") and "." in sym and not sym.startswith("^"):
        return sym.replace(".", "-")
    return sym


def _extract_annual_eps_map(income_stmt: Any) -> dict[int, float]:
    """Map fiscal year -> annual Diluted/Basic EPS from yfinance income_stmt."""
    if income_stmt is None or getattr(income_stmt, "empty", True):
        return {}

    eps_row = None
    for candidate_key in ("Diluted EPS", "Basic EPS"):
        if candidate_key in income_stmt.index:
            eps_row = income_stmt.loc[candidate_key]
            break
    if eps_row is None:
        return {}

    eps_by_year: dict[int, float] = {}
    for col_dt, val in eps_row.items():
        eps_val = _safe_float(val)
        if eps_val is None or eps_val <= 0:
            continue
        try:
            yr = pd.Timestamp(col_dt).year
            eps_by_year[yr] = eps_val
        except Exception:
            continue
    return eps_by_year


def get_stock_valuation(symbol: str, *, allow_network: bool = True) -> dict[str, Any]:
    """Compute Forward P/E, Trailing P/E, and 5-Year Historical P/E Price Bands for a stock."""
    clean_sym = symbol.strip().upper()
    yf_sym = _normalize_yf_symbol(clean_sym)
    safe_name = yf_sym.replace("^", "_IDX_").replace("/", "_")
    cache_path = VALUATION_CACHE_DIR / f"{safe_name}.json"
    now_ts = time.time()

    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                isinstance(cached, dict)
                and "pe_series" in cached
                and (
                    (now_ts - float(cached.get("cached_at", 0.0))) < STOCK_CACHE_TTL_SEC
                    or not allow_network
                )
            ):
                return cached
        except Exception:
            pass

    if not allow_network:
        return {"ok": False, "symbol": clean_sym, "error": "Valuation cache missing"}

    import yfinance as yf

    ticker = yf.Ticker(yf_sym)
    info = ticker.info or {}
    trailing_pe = _safe_float(info.get("trailingPE"))
    forward_pe = _safe_float(info.get("forwardPE"))
    trailing_eps = _safe_float(info.get("trailingEps"))
    forward_eps = _safe_float(info.get("forwardEps"))
    peg_ratio = _safe_float(info.get("pegRatio"))
    price_to_book = _safe_float(info.get("priceToBook"))
    current_price = _safe_float(info.get("currentPrice") or info.get("regularMarketPrice"))
    currency = info.get("currency") or ("THB" if clean_sym.endswith(".BK") else "USD")

    if trailing_eps is None and current_price and trailing_pe and trailing_pe > 0:
        trailing_eps = current_price / trailing_pe
    if forward_eps is None and current_price and forward_pe and forward_pe > 0:
        forward_eps = current_price / forward_pe

    eps_growth_est_pct: float | None = None
    if trailing_eps and forward_eps and trailing_eps > 0:
        eps_growth_est_pct = round((forward_eps / trailing_eps - 1.0) * 100.0, 1)

    # Compute 5-year historical P/E distribution and weekly time-series from 5y closes + annual income_stmt EPS
    pe_samples: list[float] = []
    pe_series_by_date: dict[str, float] = {}
    try:
        eps_by_year = _extract_annual_eps_map(ticker.income_stmt)
        if eps_by_year:
            hist = ticker.history(period="5y", interval="1wk")
            if hist is not None and not hist.empty and "Close" in hist.columns:
                sorted_years = sorted(eps_by_year.keys())
                for idx_dt, row in hist.iterrows():
                    close_val = _safe_float(row.get("Close"))
                    if close_val is None or close_val <= 0:
                        continue
                    ts_dt = pd.Timestamp(idx_dt)
                    yr = ts_dt.year
                    # Use same-year EPS or nearest prior fiscal year EPS
                    eps = eps_by_year.get(yr)
                    if eps is None:
                        prior = [y for y in sorted_years if y <= yr]
                        eps = eps_by_year[prior[-1]] if prior else eps_by_year[sorted_years[0]]
                    if eps and eps > 0:
                        pe = close_val / eps
                        if 1.0 <= pe <= 150.0:
                            pe_samples.append(pe)
                            pe_series_by_date[ts_dt.strftime("%Y-%m-%d")] = round(pe, 2)
    except Exception:
        pe_samples = []
        pe_series_by_date = {}

    pe_series = [{"time": dt, "value": val} for dt, val in sorted(pe_series_by_date.items())]

    pe_mean_5y: float | None = None
    pe_std_5y: float | None = None
    pe_low_band: float | None = None
    pe_high_band: float | None = None
    implied_cheap_price: float | None = None
    implied_fair_price: float | None = None
    implied_expensive_price: float | None = None
    implied_forward_fair_price: float | None = None

    if len(pe_samples) >= 10:
        pe_mean_5y = round(statistics.mean(pe_samples), 2)
        pe_std_5y = round(statistics.pstdev(pe_samples), 2)
        pe_low_band = round(max(2.0, pe_mean_5y - pe_std_5y), 2)
        pe_high_band = round(pe_mean_5y + pe_std_5y, 2)

        ref_eps = trailing_eps
        if ref_eps is None and current_price and trailing_pe and trailing_pe > 0:
            ref_eps = current_price / trailing_pe
        if ref_eps and ref_eps > 0:
            implied_cheap_price = round(pe_low_band * ref_eps, 2)
            implied_fair_price = round(pe_mean_5y * ref_eps, 2)
            implied_expensive_price = round(pe_high_band * ref_eps, 2)
        if forward_eps and forward_eps > 0:
            implied_forward_fair_price = round(pe_mean_5y * forward_eps, 2)

    # Determine buy/wait valuation verdict
    active_pe = forward_pe or trailing_pe
    pe_zone = "UNKNOWN"
    valuation_signal = "UNAVAILABLE"
    verdict_th = "ยังไม่มีข้อมูล P/E เพียงพอ"

    if pe_mean_5y is not None and trailing_pe is not None:
        if trailing_pe <= (pe_low_band or pe_mean_5y):
            pe_zone = "CHEAP"
            valuation_signal = "UNDERVALUED"
            verdict_th = "ถูกกว่าค่าเฉลี่ย 5 ปี (-1 SD) — โซนคุ้มค่าในการทยอยซื้อเมื่อกราฟกลับตัว"
        elif trailing_pe >= (pe_high_band or pe_mean_5y):
            pe_zone = "EXPENSIVE"
            if forward_pe and forward_pe < pe_mean_5y:
                valuation_signal = "ATTRACTIVE_GROWTH"
                verdict_th = "Trailing แพง แต่ Forward P/E ต่ำกว่าค่าเฉลี่ย (กำไรปีหน้าโตแรง)"
            else:
                valuation_signal = "OVERVALUED"
                verdict_th = "แพงกว่าค่าเฉลี่ย 5 ปี (+1 SD) — ระวังไล่ราคา ควรรอจังหวะย่อ"
        else:
            pe_zone = "FAIR"
            if forward_pe and trailing_pe and forward_pe < trailing_pe * 0.9:
                valuation_signal = "ATTRACTIVE_GROWTH"
                verdict_th = "ราคาเหมาะสม + Forward P/E ลดลง (กำไรมีแนวโน้มเติบโต)"
            else:
                valuation_signal = "FAIR"
                verdict_th = "ราคาอยู่ใกล้ค่าเฉลี่ย 5 ปี — ตัดสินใจตามทรงกราฟ/Stop Loss ได้"
    elif active_pe is not None:
        pe_zone = "FAIR"
        if forward_pe and trailing_pe and forward_pe < trailing_pe * 0.9:
            valuation_signal = "ATTRACTIVE_GROWTH"
            verdict_th = (
                f"Forward P/E ({forward_pe:.1f}x) ต่ำกว่า Trailing ({trailing_pe:.1f}x) — กำไรโต"
            )
        else:
            valuation_signal = "FAIR"
            verdict_th = f"P/E ปัจจุบัน {active_pe:.1f}x (ไม่มีงบ 5 ปีย้อนหลังพอสำหรับ Band)"

    payload = {
        "ok": True,
        "symbol": clean_sym,
        "currency": currency,
        "cached_at": now_ts,
        "current_price": current_price,
        "trailing_pe": round(trailing_pe, 2) if trailing_pe is not None else None,
        "forward_pe": round(forward_pe, 2) if forward_pe is not None else None,
        "trailing_eps": round(trailing_eps, 2) if trailing_eps is not None else None,
        "forward_eps": round(forward_eps, 2) if forward_eps is not None else None,
        "peg_ratio": round(peg_ratio, 2) if peg_ratio is not None else None,
        "price_to_book": round(price_to_book, 2) if price_to_book is not None else None,
        "eps_growth_est_pct": eps_growth_est_pct,
        "pe_mean_5y": pe_mean_5y,
        "pe_std_5y": pe_std_5y,
        "pe_low_band": pe_low_band,
        "pe_high_band": pe_high_band,
        "implied_cheap_price": implied_cheap_price,
        "implied_fair_price": implied_fair_price,
        "implied_expensive_price": implied_expensive_price,
        "implied_forward_fair_price": implied_forward_fair_price,
        "pe_zone": pe_zone,
        "valuation_signal": valuation_signal,
        "verdict_th": verdict_th,
        "pe_series": pe_series,
    }

    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    return payload
