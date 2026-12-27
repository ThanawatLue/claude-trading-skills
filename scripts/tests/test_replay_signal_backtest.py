"""Unit tests for scripts/replay_signal_backtest.py."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.replay_signal_backtest import compare_profiles, run_signal_replay  # noqa: E402


def _seed_ledger_db(db_path: Path) -> None:
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """CREATE TABLE signal_ledger (
                signal_id TEXT PRIMARY KEY,
                symbol TEXT,
                market TEXT,
                source_skill TEXT,
                signal_date TEXT,
                raw_score REAL,
                entry_price REAL,
                stop_price REAL,
                target_price REAL
            )"""
        )
        conn.execute(
            """CREATE TABLE signal_outcome (
                signal_id TEXT,
                horizon_days INTEGER,
                evaluation_date TEXT,
                return_pct REAL,
                mae_pct REAL,
                mfe_pct REAL,
                hit_stop INTEGER,
                hit_target INTEGER,
                theoretical_r REAL,
                is_complete INTEGER
            )"""
        )
        signals = [
            ("s1", "RJH.BK", "TH", "thai-swing-dip", "2026-11-01", 82.0, 18.0, 17.1, 19.35),
            # Duplicate scan on same day should be deduped
            ("s1_dup", "RJH.BK", "TH", "thai-swing-dip", "2026-11-01", 82.0, 18.0, 17.1, 19.35),
            ("s2", "ASEFA.BK", "TH", "thai-swing-dip", "2026-11-05", 78.0, 7.0, 6.65, 7.55),
            ("s3", "RCL.BK", "TH", "thai-swing-momentum", "2026-11-10", 72.0, 46.0, 43.7, 50.0),
            ("s4", "PTT.BK", "TH", "canslim-screener", "2026-11-12", 84.0, 32.0, None, None),
            # US signal should not leak into TH replay
            ("u1", "NVDA", "US", "canslim-screener", "2026-11-12", 88.0, 130.0, 122.0, 150.0),
        ]
        conn.executemany(
            "INSERT INTO signal_ledger VALUES (?,?,?,?,?,?,?,?,?)",
            signals,
        )
        outcomes = [
            ("s1", 20, "2026-11-28", 0.10, -0.01, 0.12, 0, 1, 2.0, 1),
            ("s1_dup", 20, "2026-11-28", 0.10, -0.01, 0.12, 0, 1, 2.0, 1),
            ("s2", 20, "2026-12-03", 0.08, -0.02, 0.09, 0, 1, 1.6, 1),
            ("s3", 20, "2026-12-08", -0.06, -0.07, 0.01, 1, 0, -1.2, 1),
            # CANSLIM without explicit stop uses fallback 5% stop -> +0.075 / 0.05 = +1.5R
            ("s4", 20, "2026-12-10", 0.075, -0.01, 0.08, 0, 0, None, 1),
            ("u1", 20, "2026-12-10", 0.12, -0.02, 0.14, 0, 1, 1.95, 1),
        ]
        conn.executemany(
            "INSERT INTO signal_outcome VALUES (?,?,?,?,?,?,?,?,?,?)",
            outcomes,
        )
        conn.commit()


def test_run_signal_replay_dedupes_applies_fees_and_caps(tmp_path: Path):
    db_path = tmp_path / "market_cache.db"
    _seed_ledger_db(db_path)

    res = run_signal_replay(db_path, market="TH", horizon=20, min_score=70.0, target_r_cap=1.5)
    assert res["market"] == "TH"
    assert res["summary"]["trades"] == 4  # s1_dup removed, u1 excluded
    assert res["summary"]["wins"] == 3
    assert res["summary"]["losses"] == 1
    assert res["summary"]["win_rate"] == 0.75
    assert res["summary"]["expectancy_r"] > 0
    assert res["summary"]["compounded_return_pct"] > 0
    assert len(res["by_source"]) == 3
    # thai-swing-dip should rank ahead of losing thai-swing-momentum
    sources_ordered = [s["source"] for s in res["by_source"]]
    assert sources_ordered.index("thai-swing-dip") < sources_ordered.index("thai-swing-momentum")


def test_compare_profiles_returns_thai_tuned_profiles(tmp_path: Path):
    db_path = tmp_path / "market_cache.db"
    _seed_ledger_db(db_path)

    cmp = compare_profiles(db_path, market="TH", horizon=20)
    assert cmp["market"] == "TH"
    assert len(cmp["profiles"]) == 4
    dip_profile = next(p for p in cmp["profiles"] if "Dip-Buy" in p["profile"])
    assert dip_profile["trades"] == 2
    assert dip_profile["win_rate"] == 1.0
    assert dip_profile["expectancy_r"] > 1.3


def test_run_walk_forward_replay_chronological_and_benchmark_alpha(tmp_path: Path):
    from scripts.replay_signal_backtest import run_walk_forward_replay

    db_path = tmp_path / "market_cache.db"
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """CREATE TABLE signal_ledger (
                signal_id TEXT PRIMARY KEY,
                symbol TEXT,
                market TEXT,
                source_skill TEXT,
                signal_date TEXT,
                raw_score REAL,
                entry_price REAL,
                stop_price REAL,
                target_price REAL
            )"""
        )
        conn.execute(
            """CREATE TABLE signal_outcome (
                signal_id TEXT,
                horizon_days INTEGER,
                evaluation_date TEXT,
                return_pct REAL,
                mae_pct REAL,
                mfe_pct REAL,
                hit_stop INTEGER,
                hit_target INTEGER,
                theoretical_r REAL,
                is_complete INTEGER
            )"""
        )
        conn.execute(
            """CREATE TABLE price_bar (
                symbol TEXT,
                date TEXT,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume REAL
            )"""
        )
        # 12 TH signals across consecutive dates; score >= 80 wins, < 70 loses
        for i in range(12):
            dt = f"2026-08-{i + 1:02d}"
            ev_dt = f"2026-09-{i + 1:02d}"
            score = 82.0 if i % 2 == 0 else 65.0
            win = score >= 80.0
            conn.execute(
                "INSERT INTO signal_ledger VALUES (?,?,?,?,?,?,?,?,?)",
                (f"t{i}", f"S{i}.BK", "TH", "vcp-screener", dt, score, 100.0, 95.0, 110.0),
            )
            conn.execute(
                "INSERT INTO signal_outcome VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    f"t{i}",
                    20,
                    ev_dt,
                    0.10 if win else -0.05,
                    -0.01 if win else -0.06,
                    0.11 if win else 0.01,
                    0 if win else 1,
                    1 if win else 0,
                    2.0 if win else -1.0,
                    1,
                ),
            )
        # Use TDEX.BK fallback (no ^SET.BK present)
        conn.executemany(
            "INSERT INTO price_bar VALUES (?,?,?,?,?,?,?)",
            [
                ("TDEX.BK", "2026-08-01", 10.0, 10.0, 10.0, 10.0, 1000),
                ("TDEX.BK", "2026-08-08", 10.0, 10.0, 10.0, 10.0, 1000),
                ("TDEX.BK", "2026-09-12", 10.5, 10.5, 10.5, 10.5, 1000),
                ("SPY", "2026-08-01", 500.0, 500.0, 500.0, 500.0, 1000),
                ("SPY", "2026-08-04", 500.0, 500.0, 500.0, 500.0, 1000),
                ("SPY", "2026-09-06", 515.0, 515.0, 515.0, 515.0, 1000),
                ("SPY", "2026-09-12", 520.0, 520.0, 520.0, 520.0, 1000),
            ],
        )
        # US signals
        for i in range(6):
            dt = f"2026-08-{i + 1:02d}"
            ev_dt = f"2026-09-{i + 1:02d}"
            conn.execute(
                "INSERT INTO signal_ledger VALUES (?,?,?,?,?,?,?,?,?)",
                (f"u{i}", f"U{i}", "US", "canslim-screener", dt, 85.0, 100.0, 95.0, 110.0),
            )
            conn.execute(
                "INSERT INTO signal_outcome VALUES (?,?,?,?,?,?,?,?,?,?)",
                (f"u{i}", 20, ev_dt, 0.08, -0.01, 0.10, 0, 1, 1.6, 1),
            )
        conn.commit()

    th_wf = run_walk_forward_replay(
        db_path, market="TH", horizon=20, train_ratio=0.5, min_train_trades=3
    )
    assert th_wf["split"]["train_rows"] == 6
    assert th_wf["split"]["test_rows"] == 6
    assert 70.0 <= th_wf["selected_params"]["min_score"] <= 82.0
    assert th_wf["test"]["win_rate"] == 1.0
    assert th_wf["benchmark"]["symbol"] == "TDEX.BK"
    assert th_wf["benchmark"]["return_pct"] == 5.0
    assert th_wf["alpha_pct"] is not None
    assert "calibration" in th_wf
    assert "entry_vs_exit" in th_wf

    us_wf = run_walk_forward_replay(
        db_path, market="US", horizon=20, train_ratio=0.5, min_train_trades=2
    )
    assert us_wf["benchmark"]["symbol"] == "SPY"
    assert us_wf["alpha_pct"] is not None


def test_sweep_stop_widths_identifies_wider_stop_out_of_sample(tmp_path: Path):
    from datetime import date, timedelta

    from scripts.replay_signal_backtest import sweep_stop_widths

    db_path = tmp_path / "market_cache.db"
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """CREATE TABLE signal_ledger (
                signal_id TEXT PRIMARY KEY,
                symbol TEXT,
                market TEXT,
                source_skill TEXT,
                signal_date TEXT,
                raw_score REAL,
                entry_price REAL,
                stop_price REAL,
                target_price REAL
            )"""
        )
        conn.execute(
            """CREATE TABLE signal_outcome (
                signal_id TEXT,
                horizon_days INTEGER,
                evaluation_date TEXT,
                return_pct REAL,
                mae_pct REAL,
                mfe_pct REAL,
                hit_stop INTEGER,
                hit_target INTEGER,
                theoretical_r REAL,
                is_complete INTEGER
            )"""
        )
        conn.execute(
            """CREATE TABLE price_bar (
                symbol TEXT,
                date TEXT,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume REAL
            )"""
        )
        # 10 TH stocks that dip -4.0% early before rallying +15%
        for i in range(10):
            sym = f"DIP{i}.BK"
            sig_dt = date(2026, 8, 1) + timedelta(days=i)
            ev_dt = sig_dt + timedelta(days=20)
            conn.execute(
                "INSERT INTO signal_ledger VALUES (?,?,?,?,?,?,?,?,?)",
                (f"d{i}", sym, "TH", "vcp-screener", sig_dt.isoformat(), 80.0, 100.0, 95.0, 112.5),
            )
            conn.execute(
                "INSERT INTO signal_outcome VALUES (?,?,?,?,?,?,?,?,?,?)",
                (f"d{i}", 20, ev_dt.isoformat(), 0.15, -0.04, 0.15, 0, 1, 3.0, 1),
            )
            bars = [(sym, sig_dt.isoformat(), 100.0, 100.5, 99.5, 100.0, 1000)]
            for d in range(1, 21):
                cur = sig_dt + timedelta(days=d)
                if d == 2:
                    bars.append((sym, cur.isoformat(), 98.0, 99.0, 96.0, 97.0, 1000))  # -4% dip
                elif d >= 10:
                    bars.append((sym, cur.isoformat(), 112.0, 115.0, 111.0, 115.0, 1000))
                else:
                    bars.append((sym, cur.isoformat(), 101.0, 103.0, 99.0, 102.0, 1000))
            conn.executemany("INSERT INTO price_bar VALUES (?,?,?,?,?,?,?)", bars)
        conn.commit()

    res = sweep_stop_widths(
        db_path,
        market="TH",
        horizon=20,
        stop_pct_grid=(3.5, 5.5, 6.5),
        target_r=2.5,
        train_ratio=0.6,
    )
    assert res["total_signals"] == 10
    assert res["recommended_stop_pct"] in (5.5, 6.5)
    tight = next(r for r in res["results"] if r["stop_pct"] == 3.5)
    wide = next(r for r in res["results"] if r["stop_pct"] == 5.5)
    assert tight["all_expectancy_r"] < 0
    assert wide["all_expectancy_r"] > 0
    assert wide["test_expectancy_r"] > tight["test_expectancy_r"]
