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
