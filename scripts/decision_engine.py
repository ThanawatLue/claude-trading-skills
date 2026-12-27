"""Explainable, data-driven paper-entry decisions.

The engine deliberately keeps feature extraction and scoring pure.  Auto-paper
passes a signal snapshot plus the symbol/source history and stores the returned
trace with the paper trade so a later outcome can be traced back to the exact
decision that opened it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any


def _number(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _first(mapping: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = _number(mapping.get(key))
        if value is not None:
            return value
    return None


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return round(max(low, min(high, value)), 4)


def _normalise_range(value: float | None, low: float, high: float) -> float | None:
    if value is None:
        return None
    if high == low:
        return 0.5
    return _clip((value - low) / (high - low))


def _wilder_rsi(closes: Sequence[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, period + 1):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    for i in range(period + 1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gain = max(delta, 0.0)
        loss = max(-delta, 0.0)
        avg_gain = ((avg_gain * (period - 1)) + gain) / period
        avg_loss = ((avg_loss * (period - 1)) + loss) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 4)


def compute_features_from_bars(
    bars: Sequence[Mapping[str, Any]] | None,
) -> dict[str, float | None]:
    """Compute technical features from chronological OHLCV bars."""
    empty: dict[str, float | None] = {
        "price": None,
        "sma20": None,
        "sma50": None,
        "sma200": None,
        "sma200_slope": None,
        "rsi": None,
        "perf_1m": None,
        "perf_3m": None,
        "volume": None,
        "avg_volume": None,
        "dollar_volume": None,
    }
    if not bars:
        return empty

    closes: list[float] = []
    volumes: list[float] = []
    dollar_vols: list[float] = []
    for bar in bars:
        close = _number(bar.get("close"))
        if close is None or close <= 0:
            continue
        closes.append(close)
        vol = _number(bar.get("volume"))
        if vol is not None and vol >= 0:
            volumes.append(vol)
            dollar_vols.append(close * vol)

    if not closes:
        return empty

    sma20 = round(sum(closes[-20:]) / 20.0, 4) if len(closes) >= 20 else None
    sma50 = round(sum(closes[-50:]) / 50.0, 4) if len(closes) >= 50 else None
    sma200 = round(sum(closes[-200:]) / 200.0, 4) if len(closes) >= 200 else None
    sma200_slope = None
    if len(closes) >= 220:
        prev_sma200 = sum(closes[-220:-20]) / 200.0
        sma200_slope = round(sma200 - prev_sma200, 4) if sma200 is not None else None
    perf_1m = (
        round((closes[-1] / closes[-22] - 1.0) * 100.0, 4)
        if len(closes) >= 22 and closes[-22] > 0
        else None
    )
    perf_3m = (
        round((closes[-1] / closes[-64] - 1.0) * 100.0, 4)
        if len(closes) >= 64 and closes[-64] > 0
        else None
    )
    last_vol = _number(bars[-1].get("volume"))
    avg_vol = round(sum(volumes[-20:]) / len(volumes[-20:]), 2) if len(volumes) >= 5 else None
    dollar_vol = (
        round(sum(dollar_vols[-20:]) / len(dollar_vols[-20:]), 2) if len(dollar_vols) >= 5 else None
    )

    return {
        "price": round(closes[-1], 4),
        "sma20": sma20,
        "sma50": sma50,
        "sma200": sma200,
        "sma200_slope": sma200_slope,
        "rsi": _wilder_rsi(closes, 14),
        "perf_1m": perf_1m,
        "perf_3m": perf_3m,
        "volume": round(last_vol, 2) if last_vol is not None and last_vol >= 0 else None,
        "avg_volume": avg_vol,
        "dollar_volume": dollar_vol,
    }


def enrich_payload_with_bars(
    payload: dict[str, Any] | None,
    bars: Sequence[Mapping[str, Any]] | None,
) -> dict[str, Any]:
    """Backfill only missing payload keys from historical OHLCV bars."""
    merged = dict(payload or {})
    if not bars:
        return merged
    computed = compute_features_from_bars(bars)
    for key, val in computed.items():
        if val is None:
            continue
        existing = merged.get(key)
        if existing is None or existing == "":
            merged[key] = val
    return merged


def extract_features(payload: dict[str, Any] | None) -> dict[str, float | None]:
    """Extract comparable features from screener payload variants."""
    raw = payload or {}
    plan = raw.get("plan") if isinstance(raw.get("plan"), dict) else {}
    price = _first(raw, "price", "current_price", "close", "entry_price")
    if price is None:
        price = _first(plan, "entry")
    sma20 = _first(raw, "sma20", "sma_20")
    sma50 = _first(raw, "sma50", "sma_50")
    sma200 = _first(raw, "sma200", "sma_200")
    n_comp = raw.get("n_component") if isinstance(raw.get("n_component"), dict) else {}
    s_comp = raw.get("s_component") if isinstance(raw.get("s_component"), dict) else {}
    l_comp = raw.get("l_component") if isinstance(raw.get("l_component"), dict) else {}
    c_comp = raw.get("c_component") if isinstance(raw.get("c_component"), dict) else {}

    volume = _first(raw, "volume")
    if volume is None:
        volume = _first(n_comp, "current_volume")
    avg_volume = _first(raw, "avg_volume", "avgVolume", "average_volume")
    if avg_volume is None:
        avg_volume = _first(n_comp, "avg_volume")
    entry = _first(plan, "entry") or _first(raw, "entry_price", "entry") or price
    stop = _first(plan, "stop") or _first(raw, "stop_price", "stop")
    target = _first(plan, "target") or _first(raw, "target_price", "target")

    volume_ratio = volume / avg_volume if volume and avg_volume and avg_volume > 0 else None
    if volume_ratio is None:
        volume_ratio = _first(n_comp, "volume_ratio")
    sma50_distance_pct = (price / sma50 - 1) * 100 if price and sma50 else None
    sma20_gap_pct = (price / sma20 - 1) * 100 if price and sma20 else None
    sma200_distance_pct = (price / sma200 - 1) * 100 if price and sma200 else None
    plan_risk_pct = (entry - stop) / entry * 100 if entry and stop and entry > stop else None
    plan_reward_pct = (
        (target - entry) / entry * 100 if entry and target and target > entry else None
    )
    plan_reward_r = (
        (target - entry) / (entry - stop)
        if entry and stop and target and entry > stop and target > entry
        else None
    )

    # These scores describe evidence of a bounce, rather than merely the
    # screener's score. Negative short-term performance is explicitly treated
    # as weak confirmation for a dip-buy entry.
    perf_1m = _first(raw, "perf_1m", "performance_1m")
    perf_3m = _first(raw, "perf_3m", "performance_3m")
    if perf_3m is None:
        perf_3m = _first(l_comp, "rs_3m_return", "stock_52w_performance")
    reversal_score = _normalise_range(perf_1m, -5.0, 5.0)
    support_score = _normalise_range(sma50_distance_pct, 0.5, 5.0)
    pullback_score = (
        _clip(1 - abs(sma20_gap_pct + 2.0) / 5.0) if sma20_gap_pct is not None else None
    )
    # If healthy support bounce is observed (support_score >= 0.5, pullback_score >= 0.5)
    # and 1m drop is not a severe falling knife (perf_1m > -3.5),
    # elevate reversal_score floor to avoid penalizing valid dip-buy consolidation
    if reversal_score is not None and support_score is not None and pullback_score is not None:
        if (
            perf_1m is not None
            and perf_1m > -3.5
            and support_score >= 0.5
            and pullback_score >= 0.5
        ):
            bounce_floor = min(0.75, 0.4 + 0.3 * support_score + 0.2 * pullback_score)
            reversal_score = max(reversal_score, round(bounce_floor, 4))
    trend_score = None
    if perf_3m is not None and sma50_distance_pct is not None:
        trend_score = _clip(
            0.5 * _normalise_range(perf_3m, 0.0, 30.0)
            + 0.5 * _normalise_range(sma50_distance_pct, 0.0, 5.0)
        )
    components = [
        x for x in (reversal_score, support_score, pullback_score, trend_score) if x is not None
    ]
    confirmation_score = sum(components) / len(components) if components else None

    if confirmation_score is None and (n_comp or l_comp):
        dist_high = _first(n_comp, "distance_from_high_pct")
        ud_ratio = _first(s_comp, "up_down_ratio")
        rs_rank = _first(l_comp, "rs_rank_percentile", "rs_rank_estimate")
        c_score = _first(c_comp, "score")
        if pullback_score is None and dist_high is not None:
            pullback_score = _clip(1.0 - abs(dist_high + 6.0) / 10.0)
        if support_score is None and ud_ratio is not None:
            support_score = _normalise_range(ud_ratio, 0.85, 1.50)
        if trend_score is None and rs_rank is not None:
            trend_score = _normalise_range(rs_rank, 50.0, 95.0)
        if reversal_score is None and c_score is not None:
            reversal_score = _normalise_range(c_score, 50.0, 95.0)
        components = [
            x for x in (reversal_score, support_score, pullback_score, trend_score) if x is not None
        ]
        confirmation_score = sum(components) / len(components) if components else None

    return {
        "price": price,
        "rsi": _first(raw, "rsi"),
        "rsi_weekly": _first(raw, "rsi_weekly", "weekly_rsi"),
        "sma20": sma20,
        "sma50": sma50,
        "sma200": sma200,
        "perf_1m": perf_1m,
        "perf_3m": perf_3m,
        "volume": volume,
        "avg_volume": avg_volume,
        "volume_ratio": round(volume_ratio, 4) if volume_ratio is not None else None,
        "sma50_distance_pct": round(sma50_distance_pct, 4)
        if sma50_distance_pct is not None
        else None,
        "sma20_gap_pct": round(sma20_gap_pct, 4) if sma20_gap_pct is not None else None,
        "sma200_distance_pct": round(sma200_distance_pct, 4)
        if sma200_distance_pct is not None
        else None,
        "plan_risk_pct": round(plan_risk_pct, 4) if plan_risk_pct is not None else None,
        "plan_reward_pct": round(plan_reward_pct, 4) if plan_reward_pct is not None else None,
        "plan_reward_r": round(plan_reward_r, 4) if plan_reward_r is not None else None,
        "reversal_score": reversal_score,
        "support_score": support_score,
        "pullback_score": pullback_score,
        "trend_score": trend_score,
        "confirmation_score": round(confirmation_score, 4)
        if confirmation_score is not None
        else None,
    }


def evaluate_signal(context: dict[str, Any]) -> dict[str, Any]:
    """Return an explainable dynamic decision trace for one candidate."""
    entry = float(context["entry"])
    stop = float(context["stop"])
    target = float(context["target"])
    bps = float(context.get("transaction_cost_bps") or 0.0)
    raw_payload = context.get("payload")
    bars = context.get("bars")
    payload = enrich_payload_with_bars(raw_payload, bars) if bars else raw_payload
    features = extract_features(payload)
    history = context.get("history") or {}
    closed_count = int(history.get("closed_count") or 0)
    wins = int(history.get("wins") or 0)
    losses = int(history.get("losses") or 0)
    sum_realized_r = float(history.get("sum_realized_r") or 0.0)

    raw_score = _number(context.get("raw_score")) or 0.0
    if 80.0 <= raw_score < 90.0:
        score_prior = 0.587
    elif raw_score >= 90.0:
        score_prior = 0.62
    elif raw_score >= 75.0:
        score_prior = 0.52
    else:
        score_prior = 0.45

    use_calibrated_prior = bool(context.get("use_calibrated_prior", False))
    cal_min_samples = int(context.get("calibration_min_samples", 10))
    calibrated_prior = context.get("calibrated_prior")
    cal_wr = None
    if use_calibrated_prior and isinstance(calibrated_prior, Mapping):
        cand_wr = _number(calibrated_prior.get("win_rate"))
        cand_n = int(calibrated_prior.get("sample_size") or 0)
        if cand_wr is not None and 0.0 < cand_wr < 1.0 and cand_n >= cal_min_samples:
            cal_wr = cand_wr

    # Bayesian shrinkage keeps a two-trade profile from becoming a permanent
    # blacklist while still lowering its expected value immediately.
    prior_n = 5.0
    anchor_wr = cal_wr if cal_wr is not None else 0.5
    posterior_win_rate = (wins + prior_n * anchor_wr) / (closed_count + prior_n)
    posterior_avg_r = sum_realized_r / (closed_count + prior_n)

    if cal_wr is not None:
        predicted_probability = round(_clip(posterior_win_rate, 0.05, 0.95), 4)
        edge_win_prob = predicted_probability
    else:
        predicted_probability = round(
            _clip(0.5 * posterior_win_rate + 0.5 * score_prior, 0.05, 0.95), 4
        )
        edge_win_prob = posterior_win_rate

    risk = entry - stop
    gross_reward_r = (target - entry) / risk if risk > 0 else 0.0
    round_trip_cost = (entry + target) * bps / 10_000
    round_trip_cost_r = round_trip_cost / risk if risk > 0 else 0.0
    net_reward_r = gross_reward_r - round_trip_cost_r

    scale_out_r = _number(context.get("scale_out_r"))
    scale_out_fraction = _number(context.get("scale_out_fraction"))
    if (
        scale_out_r is not None
        and scale_out_fraction is not None
        and 0.0 < scale_out_fraction < 1.0
        and 0.0 < scale_out_r < net_reward_r
    ):
        t1_net_r = scale_out_r - round_trip_cost_r
        effective_reward_r = (
            scale_out_fraction * t1_net_r + (1.0 - scale_out_fraction) * net_reward_r
        )
    else:
        effective_reward_r = net_reward_r

    expected_loss_r = (
        float(history["avg_loss_r"]) if history.get("avg_loss_r") is not None and losses else -1.0
    )
    expected_net_r = edge_win_prob * effective_reward_r + (1 - edge_win_prob) * expected_loss_r

    failed: list[str] = []
    confirmation = features.get("confirmation_score")
    if confirmation is None and bool(context.get("require_confirmation_features", False)):
        failed.append("missing_confirmation_features")
    elif confirmation is not None and confirmation < float(
        context.get("min_confirmation_score", 0.6)
    ):
        failed.append("reversal_not_confirmed")
    if expected_net_r < float(context.get("min_expected_net_r", 0.0)):
        failed.append("negative_expected_net_edge")
    if context.get("cooldown_active"):
        failed.append("symbol_cooldown_after_loss")

    intelligence_modifier = max(
        -15.0, min(15.0, _number(context.get("intelligence_modifier")) or 0.0)
    )
    nvdr_modifier = max(-15.0, min(15.0, _number(context.get("nvdr_modifier")) or 0.0))

    confirmation_adjustment = (confirmation - 0.5) * 20 if confirmation is not None else 0.0
    behavior_adjustment = posterior_avg_r * 10
    decision_score = (
        raw_score
        + confirmation_adjustment
        + behavior_adjustment
        + expected_net_r * 5
        + intelligence_modifier
        + nvdr_modifier
    )

    raw_confluence = context.get("confluence")
    if isinstance(raw_confluence, Mapping):
        confluence = dict(raw_confluence)
    else:
        confluence = {
            "macro_sector": context.get("regime_recommendation"),
            "fundamental_event": (
                round(intelligence_modifier, 2) if intelligence_modifier != 0.0 else None
            ),
            "technical_flow": (round(confirmation, 4) if confirmation is not None else None),
            "risk_reward": round(effective_reward_r, 4),
        }

    return {
        "version": "dynamic-v1",
        "decision": "hold" if failed else "open",
        "symbol": context.get("symbol"),
        "market": context.get("market"),
        "source_skill": context.get("source_skill"),
        "predicted_probability": predicted_probability,
        "prior_source": "calibrated" if cal_wr is not None else "score_lookup",
        "features": features,
        "confluence": confluence,
        "history": {
            "closed_count": closed_count,
            "wins": wins,
            "losses": losses,
            "sum_realized_r": round(sum_realized_r, 4),
            "avg_loss_r": round(expected_loss_r, 4),
            "posterior_win_rate": round(posterior_win_rate, 4),
            "posterior_avg_r": round(posterior_avg_r, 4),
            "cooldown_active": bool(context.get("cooldown_active")),
        },
        "execution": {
            "entry": entry,
            "stop": stop,
            "target": target,
            "gross_reward_r": round(gross_reward_r, 4),
            "round_trip_cost_r": round(round_trip_cost_r, 4),
            "net_reward_r": round(net_reward_r, 4),
            "effective_reward_r": round(effective_reward_r, 4),
        },
        "components": {
            "raw_score": round(raw_score, 4),
            "predicted_probability": predicted_probability,
            "confirmation_adjustment": round(confirmation_adjustment, 4),
            "behavior_adjustment": round(behavior_adjustment, 4),
            "intelligence_modifier": round(intelligence_modifier, 4),
            "nvdr_modifier": round(nvdr_modifier, 4),
            "gross_reward_r": round(gross_reward_r, 4),
            "effective_reward_r": round(effective_reward_r, 4),
            "expected_net_r": round(expected_net_r, 4),
            "decision_score": round(decision_score, 4),
        },
        "gates": {"failed": failed, "passed": not failed},
    }
