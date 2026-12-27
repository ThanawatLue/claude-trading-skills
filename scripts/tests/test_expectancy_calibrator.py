"""Tests for expectancy calibration helpers."""

from __future__ import annotations

import sqlite3

from scripts import expectancy_calibrator


def test_calibrate_tightens_negative_expectancy_with_enough_samples() -> None:
    stats = {"vcp-screener": {"closed_trades": 25, "expectancy_r": -0.2}}
    rows = expectancy_calibrator.calibrate_source_rules(
        source_stats=stats,
        source_rules={"vcp-screener": {"min_score": 70}},
        default_min_score=70,
        min_closed=20,
    )
    assert len(rows) == 1
    assert rows[0].action == "tighten"
    assert rows[0].suggested_min_score == 75


def test_calibrate_holds_when_sample_too_small() -> None:
    stats = {"vcp-screener": {"closed_trades": 5, "expectancy_r": -1.0}}
    rows = expectancy_calibrator.calibrate_source_rules(
        source_stats=stats,
        source_rules={},
        default_min_score=70,
        min_closed=20,
    )
    assert rows[0].action == "hold"
    assert rows[0].suggested_min_score == 70


def test_apply_calibration_only_tightens_by_default() -> None:
    calibrations = expectancy_calibrator.calibrate_source_rules(
        source_stats={
            "a": {"closed_trades": 30, "expectancy_r": -0.1},
            "b": {"closed_trades": 30, "expectancy_r": 0.8},
        },
        source_rules={"a": {"min_score": 70}, "b": {"min_score": 70}},
    )
    applied = expectancy_calibrator.apply_calibration_to_source_rules(
        {"a": {"min_score": 70}, "b": {"min_score": 70}},
        calibrations,
    )
    assert applied["a"]["min_score"] == 75
    assert applied["b"]["min_score"] == 70


def test_paper_expectancy_by_source_reads_closed_trades(tmp_path) -> None:
    db = tmp_path / "db.sqlite"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """CREATE TABLE paper_trade (
                id INTEGER PRIMARY KEY,
                source TEXT,
                market TEXT,
                status TEXT,
                realized_r REAL
            )"""
        )
        conn.executemany(
            "INSERT INTO paper_trade (source, market, status, realized_r) VALUES (?,?,?,?)",
            [
                ("vcp-screener", "US", "closed_target", 1.5),
                ("vcp-screener", "US", "closed_stop", -1.0),
                ("vcp-screener", "US", "open", None),
            ],
        )
        stats = expectancy_calibrator.paper_expectancy_by_source(conn, market="US")
    assert stats["vcp-screener"]["closed_trades"] == 2
    assert stats["vcp-screener"]["expectancy_r"] == 0.25


def test_ledger_calibration_table_lookup_and_brier_score(tmp_path) -> None:
    import json

    db = tmp_path / "db.sqlite"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """CREATE TABLE signal_ledger (
                signal_id TEXT PRIMARY KEY,
                symbol TEXT,
                market TEXT,
                source_skill TEXT,
                raw_score REAL,
                entry_price REAL,
                stop_price REAL,
                payload_json TEXT
            )"""
        )
        conn.execute(
            """CREATE TABLE signal_outcome (
                signal_id TEXT,
                horizon_days INTEGER,
                return_pct REAL,
                mae_pct REAL,
                mfe_pct REAL,
                hit_stop INTEGER,
                hit_target INTEGER,
                theoretical_r REAL,
                is_complete INTEGER
            )"""
        )
        # 10 signals in 80-89 bucket: 7 wins, 3 losses -> empirical win_rate = 0.70
        for i in range(10):
            win = i < 7
            sid = f"s{i}"
            conn.execute(
                "INSERT INTO signal_ledger VALUES (?,?,?,?,?,?,?,?)",
                (
                    sid,
                    f"SYM{i}",
                    "US",
                    "vcp-screener",
                    82.0,
                    100.0,
                    95.0,
                    json.dumps({"predicted_probability": 0.6}),
                ),
            )
            conn.execute(
                "INSERT INTO signal_outcome VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    sid,
                    20,
                    0.08 if win else -0.05,
                    -0.01 if win else -0.06,
                    0.10 if win else 0.01,
                    0 if win else 1,
                    1 if win else 0,
                    1.6 if win else -1.0,
                    1,
                ),
            )
        conn.commit()
        table = expectancy_calibrator.ledger_calibration_table(
            conn, market="US", horizon_days=20, min_samples=10
        )
        prior = expectancy_calibrator.lookup_calibrated_prior(
            table, "vcp-screener", 84.0, min_samples=10
        )
        missing = expectancy_calibrator.lookup_calibrated_prior(
            table, "vcp-screener", 84.0, min_samples=15
        )
        diag = expectancy_calibrator.diagnose_mae_mfe(conn, market="US", horizon_days=20)

    assert prior is not None
    assert prior["win_rate"] == 0.7
    assert prior["sample_size"] == 10
    assert missing is None
    # Brier score for p=0.6 vs 7 ones (0.16*7=1.12) + 3 zeros (0.36*3=1.08) -> 2.2/10 = 0.22
    assert table["brier_score"] == 0.22
    assert diag["stopped_trades"] == 3
    assert diag["entry_failures"] == 3
    assert diag["premature_stops"] == 0
