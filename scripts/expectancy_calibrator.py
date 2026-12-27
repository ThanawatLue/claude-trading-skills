"""Advisory expectancy calibration for auto-paper source score gates.

Uses closed paper trades (and optionally ledger horizons) to suggest
min_score adjustments. Never auto-writes config unless explicitly applied
with a sample-size gate — calibration is advisory by default.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MIN_CLOSED_TRADES = 20
NEGATIVE_EXPECTANCY = 0.0
STRONG_EXPECTANCY = 0.4
SCORE_BUMP_ON_NEGATIVE = 5.0
SCORE_CUT_ON_STRONG = 2.0
SCORE_FLOOR = 60.0
SCORE_CEILING = 90.0


@dataclass(frozen=True)
class SourceCalibration:
    source: str
    closed_trades: int
    expectancy_r: float | None
    current_min_score: float
    suggested_min_score: float
    action: str
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "closed_trades": self.closed_trades,
            "expectancy_r": self.expectancy_r,
            "current_min_score": self.current_min_score,
            "suggested_min_score": self.suggested_min_score,
            "action": self.action,
            "reason": self.reason,
        }


def _expectancy_from_rows(rows: list[sqlite3.Row]) -> tuple[int, float | None]:
    closed = [r for r in rows if r["realized_r"] is not None]
    if not closed:
        return 0, None
    values = [float(r["realized_r"]) for r in closed]
    wins = [v for v in values if v > 0]
    losses = [v for v in values if v <= 0]
    win_rate = len(wins) / len(values)
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    expectancy = win_rate * avg_win + (1.0 - win_rate) * avg_loss
    return len(values), round(expectancy, 4)


def paper_expectancy_by_source(
    conn: sqlite3.Connection, market: str | None = None
) -> dict[str, dict[str, Any]]:
    """Compute expectancy_r per paper source from closed trades."""
    where = "WHERE status != 'open' AND realized_r IS NOT NULL"
    params: list[Any] = []
    if market:
        where += " AND market = ?"
        params.append(market.upper())
    try:
        rows = conn.execute(
            f"""SELECT source, realized_r FROM paper_trade {where}""",
            params,
        ).fetchall()
    except sqlite3.OperationalError:
        return {}

    by_source: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        source = (row["source"] or "unknown").strip() or "unknown"
        by_source.setdefault(source, []).append(row)

    out: dict[str, dict[str, Any]] = {}
    for source, source_rows in by_source.items():
        n, exp = _expectancy_from_rows(source_rows)
        out[source] = {"closed_trades": n, "expectancy_r": exp}
    return out


def calibrate_source_rules(
    *,
    source_stats: Mapping[str, Mapping[str, Any]],
    source_rules: Mapping[str, Mapping[str, Any]] | None,
    default_min_score: float = 70.0,
    min_closed: int = MIN_CLOSED_TRADES,
) -> list[SourceCalibration]:
    """Return advisory min_score suggestions per source."""
    rules = source_rules or {}
    results: list[SourceCalibration] = []
    for source, stats in sorted(source_stats.items()):
        closed = int(stats.get("closed_trades") or 0)
        exp = stats.get("expectancy_r")
        current = float(rules.get(source, {}).get("min_score", default_min_score))
        if closed < min_closed:
            results.append(
                SourceCalibration(
                    source=source,
                    closed_trades=closed,
                    expectancy_r=float(exp) if exp is not None else None,
                    current_min_score=current,
                    suggested_min_score=current,
                    action="hold",
                    reason=f"sample {closed} < min_closed {min_closed}",
                )
            )
            continue
        if exp is None:
            results.append(
                SourceCalibration(
                    source=source,
                    closed_trades=closed,
                    expectancy_r=None,
                    current_min_score=current,
                    suggested_min_score=current,
                    action="hold",
                    reason="expectancy unavailable",
                )
            )
            continue
        exp_f = float(exp)
        if exp_f < NEGATIVE_EXPECTANCY:
            suggested = min(SCORE_CEILING, current + SCORE_BUMP_ON_NEGATIVE)
            action = "tighten" if suggested > current else "hold"
            reason = f"negative expectancy {exp_f:.3f}R"
        elif exp_f >= STRONG_EXPECTANCY:
            suggested = max(SCORE_FLOOR, current - SCORE_CUT_ON_STRONG)
            action = "ease" if suggested < current else "hold"
            reason = f"strong expectancy {exp_f:.3f}R"
        else:
            suggested = current
            action = "hold"
            reason = f"expectancy {exp_f:.3f}R within band"
        results.append(
            SourceCalibration(
                source=source,
                closed_trades=closed,
                expectancy_r=exp_f,
                current_min_score=current,
                suggested_min_score=suggested,
                action=action,
                reason=reason,
            )
        )
    return results


def apply_calibration_to_source_rules(
    source_rules: dict[str, dict[str, Any]],
    calibrations: list[SourceCalibration],
    *,
    apply_actions: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Return a copy of source_rules with suggested min_score applied."""
    apply_actions = apply_actions or {"tighten"}
    updated = {k: dict(v) for k, v in source_rules.items()}
    for row in calibrations:
        if row.action not in apply_actions:
            continue
        if row.suggested_min_score == row.current_min_score:
            continue
        bucket = updated.setdefault(row.source, {})
        bucket["min_score"] = row.suggested_min_score
    return updated


def _score_bucket(raw_score: float | None) -> str:
    if raw_score is None:
        return "unknown"
    try:
        val = float(raw_score)
    except (TypeError, ValueError):
        return "unknown"
    if val >= 90.0:
        return "90+"
    if val >= 80.0:
        return "80-89"
    if val >= 70.0:
        return "70-79"
    if val >= 60.0:
        return "60-69"
    return "<60"


def _default_score_prior(raw_score: float | None) -> float:
    if raw_score is None:
        return 0.5
    val = float(raw_score)
    if val >= 90.0:
        return 0.62
    if val >= 80.0:
        return 0.587
    if val >= 75.0:
        return 0.52
    return 0.45


def _normalize_skill(source: str | None) -> str:
    return str(source or "unknown").strip().lower().replace("_", "-").replace(" ", "-")


def ledger_calibration_table(
    conn: sqlite3.Connection,
    *,
    market: str | None = None,
    horizon_days: int = 20,
    min_samples: int = 10,
) -> dict[str, Any]:
    """Compute empirical win-rate, return, R, and Brier score from completed outcomes."""
    where = ["o.horizon_days = ?", "o.is_complete = 1", "o.return_pct IS NOT NULL"]
    params: list[Any] = [int(horizon_days)]
    if market:
        where.append("UPPER(s.market) = ?")
        params.append(market.upper())
    try:
        rows = conn.execute(
            f"""SELECT s.source_skill, s.raw_score, s.payload_json,
                       o.return_pct, o.mae_pct, o.mfe_pct, o.theoretical_r
                FROM signal_ledger s
                JOIN signal_outcome o ON o.signal_id = s.signal_id
                WHERE {" AND ".join(where)}""",
            params,
        ).fetchall()
    except sqlite3.OperationalError:
        return {
            "market": market.upper() if market else None,
            "horizon_days": int(horizon_days),
            "min_samples": int(min_samples),
            "total_samples": 0,
            "brier_score": None,
            "by_source": {},
            "buckets": {},
        }

    grouped: dict[tuple[str, str], list[dict[str, float | None]]] = {}
    by_source_all: dict[str, list[dict[str, float | None]]] = {}
    by_bucket_all: dict[str, list[dict[str, float | None]]] = {}
    all_brier: list[float] = []

    for row in rows:
        src = _normalize_skill(row[0])
        raw_score = float(row[1]) if row[1] is not None else None
        bucket = _score_bucket(raw_score)
        ret = float(row[3])
        mae = float(row[4]) if row[4] is not None else None
        mfe = float(row[5]) if row[5] is not None else None
        theo_r = float(row[6]) if row[6] is not None else None
        pred = None
        if row[2]:
            try:
                payload = json.loads(row[2])
                if isinstance(payload, dict):
                    raw_pred = payload.get("predicted_probability") or payload.get(
                        "win_probability"
                    )
                    if raw_pred is not None:
                        pred = float(raw_pred)
            except (TypeError, ValueError, json.JSONDecodeError):
                pred = None
        if pred is None or not (0.0 <= pred <= 1.0):
            pred = _default_score_prior(raw_score)
        outcome = 1.0 if ret > 0 else 0.0
        brier = (pred - outcome) ** 2
        all_brier.append(brier)
        rec = {
            "outcome": outcome,
            "ret": ret,
            "mae": mae,
            "mfe": mfe,
            "theo_r": theo_r,
            "pred": pred,
            "brier": brier,
        }
        grouped.setdefault((src, bucket), []).append(rec)
        by_source_all.setdefault(src, []).append(rec)
        by_bucket_all.setdefault(bucket, []).append(rec)

    def _agg(items: list[dict[str, float | None]]) -> dict[str, Any]:
        n = len(items)
        wins = sum(1 for x in items if x["outcome"] == 1.0)
        rets = [float(x["ret"]) for x in items if x["ret"] is not None]
        maes = [float(x["mae"]) for x in items if x["mae"] is not None]
        mfes = [float(x["mfe"]) for x in items if x["mfe"] is not None]
        rs = [float(x["theo_r"]) for x in items if x["theo_r"] is not None]
        briers = [float(x["brier"]) for x in items if x["brier"] is not None]
        return {
            "sample_size": n,
            "wins": wins,
            "win_rate": round(wins / n, 4) if n else None,
            "avg_return_pct": round(sum(rets) / len(rets), 4) if rets else None,
            "avg_theoretical_r": round(sum(rs) / len(rs), 4) if rs else None,
            "avg_mae_pct": round(sum(maes) / len(maes), 4) if maes else None,
            "avg_mfe_pct": round(sum(mfes) / len(mfes), 4) if mfes else None,
            "brier_score": round(sum(briers) / len(briers), 4) if briers else None,
            "is_reliable": n >= int(min_samples),
        }

    by_source: dict[str, dict[str, Any]] = {}
    for src, items in sorted(by_source_all.items()):
        src_map: dict[str, Any] = {"__all__": _agg(items)}
        for (g_src, bucket), g_items in sorted(grouped.items()):
            if g_src == src:
                src_map[bucket] = _agg(g_items)
        by_source[src] = src_map

    buckets = {b: _agg(items) for b, items in sorted(by_bucket_all.items())}
    return {
        "market": market.upper() if market else None,
        "horizon_days": int(horizon_days),
        "min_samples": int(min_samples),
        "total_samples": len(rows),
        "brier_score": round(sum(all_brier) / len(all_brier), 4) if all_brier else None,
        "by_source": by_source,
        "buckets": buckets,
    }


def lookup_calibrated_prior(
    table: Mapping[str, Any] | None,
    source_skill: str | None,
    raw_score: float | None,
    *,
    min_samples: int = 10,
) -> dict[str, Any] | None:
    """Return empirical win-rate prior for (source, score_bucket) or source aggregate."""
    if not isinstance(table, Mapping):
        return None
    by_source = table.get("by_source")
    if not isinstance(by_source, Mapping):
        return None
    src_map = by_source.get(_normalize_skill(source_skill))
    if not isinstance(src_map, Mapping):
        return None
    bucket = _score_bucket(raw_score)
    for key in (bucket, "__all__"):
        entry = src_map.get(key)
        if not isinstance(entry, Mapping):
            continue
        if (
            int(entry.get("sample_size") or 0) >= int(min_samples)
            and entry.get("win_rate") is not None
        ):
            return {
                "source": _normalize_skill(source_skill),
                "bucket": key,
                "win_rate": float(entry["win_rate"]),
                "sample_size": int(entry["sample_size"]),
                "avg_theoretical_r": entry.get("avg_theoretical_r"),
            }
    return None


def diagnose_mae_mfe(
    conn: sqlite3.Connection,
    *,
    market: str | None = None,
    horizon_days: int = 20,
) -> dict[str, Any]:
    """Separate entry timing failures from premature stop-outs using MAE/MFE."""
    where = ["o.horizon_days = ?", "o.is_complete = 1"]
    params: list[Any] = [int(horizon_days)]
    if market:
        where.append("UPPER(s.market) = ?")
        params.append(market.upper())
    try:
        rows = conn.execute(
            f"""SELECT s.entry_price, s.stop_price, o.mae_pct, o.mfe_pct, o.hit_stop
                FROM signal_ledger s
                JOIN signal_outcome o ON o.signal_id = s.signal_id
                WHERE {" AND ".join(where)}""",
            params,
        ).fetchall()
    except sqlite3.OperationalError:
        return {
            "total_completed": 0,
            "stopped_trades": 0,
            "entry_failures": 0,
            "premature_stops": 0,
            "ambiguous_stops": 0,
            "diagnosis": "insufficient_samples",
        }

    stopped = 0
    entry_failures = 0
    premature_stops = 0
    ambiguous_stops = 0
    for row in rows:
        hit_stop = bool(row[4])
        if not hit_stop:
            continue
        entry = float(row[0]) if row[0] is not None else None
        stop = float(row[1]) if row[1] is not None else None
        mfe = float(row[3]) if row[3] is not None else None
        if entry and stop and entry > stop > 0:
            risk_pct = (entry - stop) / entry
        else:
            risk_pct = 0.05
        if risk_pct <= 0:
            continue
        stopped += 1
        mfe_r = (mfe / risk_pct) if mfe is not None else 0.0
        if mfe_r < 0.5:
            entry_failures += 1
        elif mfe_r >= 1.0:
            premature_stops += 1
        else:
            ambiguous_stops += 1

    if stopped < 3:
        diagnosis = "insufficient_samples"
    elif entry_failures > premature_stops * 1.5:
        diagnosis = "entry_timing_issue"
    elif premature_stops > entry_failures * 1.5:
        diagnosis = "stop_width_or_exit_issue"
    else:
        diagnosis = "balanced"

    return {
        "total_completed": len(rows),
        "stopped_trades": stopped,
        "entry_failures": entry_failures,
        "premature_stops": premature_stops,
        "ambiguous_stops": ambiguous_stops,
        "diagnosis": diagnosis,
    }


def run_calibration(
    conn: sqlite3.Connection,
    *,
    market: str | None = None,
    source_rules: Mapping[str, Mapping[str, Any]] | None = None,
    default_min_score: float = 70.0,
    min_closed: int = MIN_CLOSED_TRADES,
    apply: bool = False,
) -> dict[str, Any]:
    stats = paper_expectancy_by_source(conn, market=market)
    calibrations = calibrate_source_rules(
        source_stats=stats,
        source_rules=source_rules,
        default_min_score=default_min_score,
        min_closed=min_closed,
    )
    applied_rules = None
    if apply:
        applied_rules = apply_calibration_to_source_rules(dict(source_rules or {}), calibrations)
    return {
        "market": market,
        "min_closed": min_closed,
        "apply": apply,
        "sources": [c.as_dict() for c in calibrations],
        "applied_source_rules": applied_rules,
        "ledger_calibration": ledger_calibration_table(
            conn, market=market, horizon_days=20, min_samples=10
        ),
        "mae_mfe_diagnosis": diagnose_mae_mfe(conn, market=market, horizon_days=20),
    }


def write_calibration_report(result: dict[str, Any], output_path: str | Path) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
