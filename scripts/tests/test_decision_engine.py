from __future__ import annotations

from scripts.decision_engine import evaluate_signal, extract_features


def test_extract_features_reads_thai_swing_payload_aliases() -> None:
    features = extract_features(
        {
            "price": 3.02,
            "rsi": 47.8,
            "rsi_weekly": 65.9,
            "sma20": 3.11,
            "sma50": 2.93,
            "perf_1m": -4.4,
            "perf_3m": 56.5,
            "volume": 470_401,
            "avg_volume": 275_795.3,
            "plan": {"entry": 3.02, "stop": 2.95, "target": 3.16},
        }
    )

    assert features["volume_ratio"] > 1.7
    assert features["sma50_distance_pct"] > 3
    assert features["sma20_gap_pct"] < -2
    assert features["plan_reward_r"] == 2.0


def test_evaluate_signal_exposes_weak_reversal_as_a_decision_failure() -> None:
    trace = evaluate_signal(
        {
            "symbol": "KCC.BK",
            "market": "TH",
            "source_skill": "thai-swing-dip",
            "raw_score": 84.0,
            "payload": {
                "price": 3.02,
                "rsi": 47.8,
                "rsi_weekly": 65.9,
                "sma20": 3.11,
                "sma50": 2.93,
                "perf_1m": -4.4,
                "perf_3m": 56.5,
                "volume": 470_401,
                "avg_volume": 275_795.3,
                "plan": {"entry": 3.02, "stop": 2.95, "target": 3.16},
            },
            "entry": 3.02,
            "stop": 2.95,
            "target": 3.16,
            "transaction_cost_bps": 21.692,
            "history": {"closed_count": 0, "wins": 0, "losses": 0, "sum_realized_r": 0},
        }
    )

    assert trace["features"]["reversal_score"] < 0.6
    assert "reversal_not_confirmed" in trace["gates"]["failed"]
    assert trace["decision"] == "hold"


def test_evaluate_signal_accounts_for_history_and_round_trip_cost() -> None:
    trace = evaluate_signal(
        {
            "symbol": "KCC.BK",
            "market": "TH",
            "source_skill": "thai-swing-dip",
            "raw_score": 85.5,
            "payload": {},
            "entry": 3.0,
            "stop": 2.8,
            "target": 3.4,
            "transaction_cost_bps": 21.692,
            "history": {"closed_count": 2, "wins": 0, "losses": 2, "sum_realized_r": -2.3},
        }
    )

    assert trace["execution"]["round_trip_cost_r"] > 0
    assert trace["history"]["posterior_win_rate"] < 0.5
    assert trace["components"]["expected_net_r"] < trace["components"]["gross_reward_r"]


def test_evaluate_signal_calibrated_predicted_probability() -> None:
    # 0 trades history -> posterior_win_rate = 0.5
    # raw_score = 85.0 -> score_prior = 0.587
    # predicted_probability = 0.5 * 0.5 + 0.5 * 0.587 = 0.5435
    trace = evaluate_signal(
        {
            "symbol": "PTTGC.BK",
            "market": "TH",
            "source_skill": "thai-swing-dip",
            "raw_score": 85.0,
            "payload": {},
            "entry": 30.0,
            "stop": 28.5,
            "target": 33.0,
            "history": {"closed_count": 0, "wins": 0, "losses": 0, "sum_realized_r": 0},
        }
    )
    assert trace["predicted_probability"] == 0.5435
    assert trace["components"]["predicted_probability"] == 0.5435


def test_extract_features_dip_buy_reversal_score_bounce_floor() -> None:
    # Mild pullback (-1.5%) with strong support (+3% above SMA50) and good pullback gap (-2%)
    features_mild = extract_features(
        {
            "price": 10.0,
            "sma20": 10.2,  # gap -1.96% -> pullback_score high
            "sma50": 9.7,  # dist +3.09% -> support_score high
            "perf_1m": -1.5,
        }
    )
    # Reversal score elevated by bounce floor above raw -1.5% normalisation (0.35)
    assert features_mild["reversal_score"] is not None
    assert features_mild["reversal_score"] >= 0.60

    # Severe falling knife (-4.4%) does not get elevated
    features_knife = extract_features(
        {
            "price": 10.0,
            "sma20": 10.2,
            "sma50": 9.7,
            "perf_1m": -4.4,
        }
    )
    assert features_knife["reversal_score"] is not None
    assert features_knife["reversal_score"] < 0.20


def test_extract_features_canslim_component_confirmation() -> None:
    features = extract_features(
        {
            "price": 45.0,
            "c_component": {"score": 90},
            "n_component": {
                "current_volume": 1_918_083,
                "avg_volume": 2_771_090,
                "volume_ratio": 0.69,
                "distance_from_high_pct": -5.3,
                "breakout_detected": False,
            },
            "s_component": {"up_down_ratio": 1.09},
            "l_component": {
                "rs_3m_return": 11.36,
                "stock_52w_performance": 23.61,
                "rs_rank_estimate": 81,
            },
        }
    )

    assert features["volume"] == 1_918_083
    assert features["avg_volume"] == 2_771_090
    assert features["volume_ratio"] is not None and abs(features["volume_ratio"] - 0.6922) < 0.01
    assert features["perf_3m"] == 11.36
    assert features["pullback_score"] is not None and features["pullback_score"] >= 0.90
    assert features["support_score"] is not None
    assert features["trend_score"] is not None and features["trend_score"] > 0.60
    assert features["reversal_score"] is not None and features["reversal_score"] > 0.80
    assert features["confirmation_score"] is not None and features["confirmation_score"] >= 0.65


def _make_uptrend_bars(count: int = 75, start_close: float = 10.0) -> list[dict[str, float]]:
    bars: list[dict[str, float]] = []
    for i in range(count):
        close = round(start_close + i * 0.08, 4)
        bars.append(
            {
                "date": f"2026-01-{(i % 28) + 1:02d}",
                "open": round(close - 0.04, 4),
                "high": round(close + 0.12, 4),
                "low": round(close - 0.12, 4),
                "close": close,
                "volume": 1_000_000.0 + (i * 5_000.0),
            }
        )
    return bars


def test_compute_and_enrich_features_from_bars_preserves_explicit_values() -> None:
    from scripts.decision_engine import compute_features_from_bars, enrich_payload_with_bars

    bars = _make_uptrend_bars(75)
    computed = compute_features_from_bars(bars)

    assert computed["price"] == bars[-1]["close"]
    assert computed["sma20"] is not None
    assert computed["sma50"] is not None
    assert computed["sma200"] is None
    assert computed["rsi"] is not None and 50.0 < computed["rsi"] <= 100.0
    assert computed["perf_1m"] is not None and computed["perf_1m"] > 0
    assert computed["perf_3m"] is not None and computed["perf_3m"] > 0
    assert computed["avg_volume"] is not None and computed["avg_volume"] > 0
    assert computed["dollar_volume"] is not None and computed["dollar_volume"] > 0

    enriched = enrich_payload_with_bars({"rsi": 42.5, "sma20": None}, bars)
    assert enriched["rsi"] == 42.5  # explicit value preserved
    assert enriched["sma20"] == computed["sma20"]  # missing value backfilled
    assert enriched["sma50"] == computed["sma50"]


def test_evaluate_signal_enriches_empty_payload_from_bars() -> None:
    bars = _make_uptrend_bars(75)
    trace = evaluate_signal(
        {
            "symbol": "CENTEL.BK",
            "market": "TH",
            "source_skill": "canslim-screener",
            "raw_score": 82.0,
            "payload": {},
            "bars": bars,
            "entry": bars[-1]["close"],
            "stop": round(bars[-1]["close"] * 0.95, 4),
            "target": round(bars[-1]["close"] * 1.125, 4),
            "require_confirmation_features": True,
            "history": {"closed_count": 0, "wins": 0, "losses": 0, "sum_realized_r": 0},
        }
    )

    assert trace["features"]["sma20"] is not None
    assert trace["features"]["sma50"] is not None
    assert trace["features"]["rsi"] is not None
    assert trace["features"]["confirmation_score"] is not None
    assert "missing_confirmation_features" not in trace["gates"]["failed"]
    assert "confluence" in trace


def test_evaluate_signal_blocks_missing_confirmation_when_required() -> None:
    trace = evaluate_signal(
        {
            "symbol": "CENTEL.BK",
            "market": "TH",
            "source_skill": "canslim-screener",
            "raw_score": 82.0,
            "payload": {},
            "entry": 44.75,
            "stop": 42.25,
            "target": 51.0,
            "require_confirmation_features": True,
            "history": {"closed_count": 0, "wins": 0, "losses": 0, "sum_realized_r": 0},
        }
    )

    assert trace["features"]["confirmation_score"] is None
    assert "missing_confirmation_features" in trace["gates"]["failed"]
    assert trace["decision"] == "hold"


def test_evaluate_signal_scale_out_payoff_reduces_effective_reward() -> None:
    common = {
        "symbol": "AAPL",
        "market": "US",
        "source_skill": "vcp-screener",
        "raw_score": 85.0,
        "payload": {},
        "entry": 100.0,
        "stop": 95.0,
        "target": 112.5,  # 2.5R
        "transaction_cost_bps": 10.0,
        "history": {"closed_count": 0, "wins": 0, "losses": 0, "sum_realized_r": 0},
    }
    binary = evaluate_signal(common)
    scaled = evaluate_signal({**common, "scale_out_r": 1.5, "scale_out_fraction": 0.5})

    assert scaled["execution"]["effective_reward_r"] < binary["execution"]["net_reward_r"]
    assert scaled["components"]["expected_net_r"] < binary["components"]["expected_net_r"]


def test_evaluate_signal_uses_calibrated_prior_only_with_sufficient_samples() -> None:
    common = {
        "symbol": "MSFT",
        "market": "US",
        "source_skill": "vcp-screener",
        "raw_score": 85.0,
        "payload": {},
        "entry": 100.0,
        "stop": 95.0,
        "target": 110.0,
        "use_calibrated_prior": True,
        "calibration_min_samples": 10,
        "history": {"closed_count": 0, "wins": 0, "losses": 0, "sum_realized_r": 0},
    }
    # Sufficient empirical sample (win_rate=0.30) shifts probability down & expected R negative
    calibrated = evaluate_signal(
        {
            **common,
            "calibrated_prior": {"win_rate": 0.30, "sample_size": 15, "bucket": "80-89"},
        }
    )
    assert calibrated["predicted_probability"] == 0.3
    assert calibrated["components"]["expected_net_r"] < 0
    assert "negative_expected_net_edge" in calibrated["gates"]["failed"]

    # Insufficient sample falls back to legacy formula (0.5435)
    fallback = evaluate_signal(
        {
            **common,
            "calibrated_prior": {"win_rate": 0.30, "sample_size": 4, "bucket": "80-89"},
        }
    )
    assert fallback["predicted_probability"] == 0.5435


def test_evaluate_signal_incorporates_intelligence_and_nvdr_modifiers() -> None:
    base = evaluate_signal(
        {
            "symbol": "PTT.BK",
            "market": "TH",
            "source_skill": "vcp-screener",
            "raw_score": 80.0,
            "payload": {},
            "entry": 30.0,
            "stop": 28.5,
            "target": 33.75,
            "history": {"closed_count": 0, "wins": 0, "losses": 0, "sum_realized_r": 0},
        }
    )
    boosted = evaluate_signal(
        {
            "symbol": "PTT.BK",
            "market": "TH",
            "source_skill": "vcp-screener",
            "raw_score": 80.0,
            "payload": {},
            "entry": 30.0,
            "stop": 28.5,
            "target": 33.75,
            "intelligence_modifier": 25.0,  # clamped to 15.0
            "nvdr_modifier": 10.0,
            "history": {"closed_count": 0, "wins": 0, "losses": 0, "sum_realized_r": 0},
        }
    )
    assert boosted["components"]["intelligence_modifier"] == 15.0
    assert boosted["components"]["nvdr_modifier"] == 10.0
    assert boosted["components"]["decision_score"] == round(
        base["components"]["decision_score"] + 25.0, 4
    )
    assert set(boosted["confluence"].keys()) == {
        "macro_sector",
        "fundamental_event",
        "technical_flow",
        "risk_reward",
    }
