#!/usr/bin/env python3
"""Unit tests for Jules AI Fund MFE Ratchet stop and Resistance-Aware target calculation."""

import shutil
import sqlite3
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

PAPER_SCRIPT_DIR = PROJECT_ROOT / "skills" / "paper-trade-simulator" / "scripts"
if str(PAPER_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(PAPER_SCRIPT_DIR))

import paper_trade
import update_marks

import scripts.jules_fund as jf
import scripts.jules_scout as js


class TestJulesRatchetAndResistance(unittest.TestCase):
    def setUp(self):
        self.unique_id = uuid.uuid4().hex[:8]
        self.test_dir = PROJECT_ROOT / "state" / f"test_jules_ratchet_{self.unique_id}"
        self.test_dir.mkdir(parents=True, exist_ok=True)
        self.test_db = self.test_dir / "test_market_cache.db"
        self.test_orders = self.test_dir / "orders"
        self.test_orders.mkdir(parents=True, exist_ok=True)

        # Patch paths in paper_trade, update_marks, jules_fund, and jules_scout
        self.patch_pt_db = patch.object(paper_trade, "DB_PATH", self.test_db)
        self.patch_um_db = patch.object(update_marks, "DB_PATH", self.test_db)
        self.patch_jf_db = patch.object(jf, "DB_PATH", self.test_db)
        self.patch_js_db = patch.object(js, "DB_PATH", self.test_db)
        self.patch_jf_pt_db = patch.object(jf.paper_trade, "DB_PATH", self.test_db)
        self.patch_jf_orders = patch.object(jf, "ORDERS_DIR", self.test_orders)
        self.patch_jf_processed = patch.object(
            jf, "PROCESSED_ORDERS_DIR", self.test_orders / "processed"
        )

        self.patch_pt_db.start()
        self.patch_um_db.start()
        self.patch_jf_db.start()
        self.patch_js_db.start()
        self.patch_jf_pt_db.start()
        self.patch_jf_orders.start()
        self.patch_jf_processed.start()

        # Initialize schema
        with sqlite3.connect(self.test_db) as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS price_bar (
                    symbol TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL
                )"""
            )

    def tearDown(self):
        self.patch_pt_db.stop()
        self.patch_um_db.stop()
        self.patch_jf_db.stop()
        self.patch_js_db.stop()
        self.patch_jf_pt_db.stop()
        self.patch_jf_orders.stop()
        self.patch_jf_processed.stop()
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_jules_ratchet_breakeven_trigger(self):
        """Verify that when a jules_ai trade reaches T1 (+1.0R), 50% is scaled out,
        stop is moved to breakeven (+0.05R buffer), and subsequent reversal closes
        the remaining runner as closed_ratchet while preserving T1 profits."""
        trade = jf.execute_buy(
            symbol="TEST.BK",
            shares=500,
            entry=10.0,
            stop=9.0,  # Risk = 1.0 THB per share
            target=12.5,
            thesis="Testing two-tier scale-out and breakeven ratchet",
        )
        self.assertEqual(trade["symbol"], "TEST.BK")
        self.assertEqual(trade["source"], "jules_ai")

        pos = paper_trade.list_positions(status_filter="open")[0]
        self.assertEqual(pos["stop_price"], 9.0)

        # Step 0: Price rises to 10.55 (+0.55R) -> NO premature ratchet or scale-out! Stop stays at 9.0
        with patch("update_marks._now_iso", return_value="2026-09-15T09:15:00+00:00"):
            with patch("update_marks._fetch_price", return_value=10.55):
                res0 = update_marks.update_all()
        self.assertEqual(res0[0]["action"], "marked")
        self.assertNotIn("scale_out", res0[0])
        pos_after_half_r = paper_trade.list_positions(status_filter="open")[0]
        self.assertEqual(pos_after_half_r["stop_price"], 9.0)  # Preserved initial stop!

        # Step 1: Price reaches T1 at 11.05 (+1.05R) -> triggers 50% scale-out and shifts stop to breakeven
        with patch("update_marks._now_iso", return_value="2026-09-15T09:30:00+00:00"):
            with patch("update_marks._fetch_price", return_value=11.05):
                res1 = update_marks.update_all()

        self.assertEqual(res1[0]["action"], "marked")
        self.assertIn("scale_out", res1[0])
        pos_after_t1 = paper_trade.list_positions(status_filter="open")[0]
        # Stop should now be ratcheted to breakeven quantized to SET tick (>= entry + 1 tick: 10.0 + 0.10 = 10.10)
        self.assertAlmostEqual(pos_after_t1["stop_price"], 10.10)

        # Step 2: Price dumps back to 9.80 (below ratcheted stop 10.10)
        with patch("update_marks._now_iso", return_value="2026-09-15T10:00:00+00:00"):
            with patch("update_marks._fetch_price", return_value=9.80):
                res2 = update_marks.update_all()

        self.assertEqual(res2[0]["action"], "auto_closed_ratchet")
        closed_pos = paper_trade.list_positions(status_filter="closed")[0]
        self.assertEqual(closed_pos["status"], "closed_ratchet")
        self.assertAlmostEqual(closed_pos["exit_price"], 10.10)
        # Net PnL is positive because 50% scale-out was banked at 1.0R!
        self.assertGreater(closed_pos["realized_pnl"], 100.0)

    def test_jules_ratchet_tier2_lock_profit(self):
        """Verify that runner reaching +2.05R raises stop to +1.0R."""
        jf.execute_buy(
            symbol="TEST2.BK",
            shares=500,
            entry=10.0,
            stop=9.0,  # Risk = 1.0 THB
            target=12.5,
            thesis="Testing runner ratchet at 2.0R",
        )

        # Price rises to 12.05 (+2.05R) -> triggers scale-out at 1.5R and runner tier [2.0, 1.0] -> stop moves to 10.0 + 1.0*1.0 = 11.0
        with patch("update_marks._now_iso", return_value="2026-09-15T09:30:00+00:00"):
            with patch("update_marks._fetch_price", return_value=12.05):
                update_marks.update_all()

        pos = paper_trade.list_positions(status_filter="open")[0]
        self.assertAlmostEqual(pos["stop_price"], 11.0)

        # Price drops to 10.30 -> auto-closes at 11.0 with locked profit
        with patch("update_marks._now_iso", return_value="2026-09-15T10:00:00+00:00"):
            with patch("update_marks._fetch_price", return_value=10.30):
                res = update_marks.update_all()

        self.assertEqual(res[0]["action"], "auto_closed_ratchet")
        closed = paper_trade.list_positions(status_filter="closed")[0]
        self.assertAlmostEqual(closed["exit_price"], 11.0)
        self.assertGreater(closed["realized_pnl"], 300.0)

    def test_resistance_aware_target_calculation(self):
        """Verify that find_nearest_resistance detects swing high and caps target at resistance pivot."""
        # Insert historical price bars for MOMO.BK (using valid SET tick 10.80)
        with sqlite3.connect(self.test_db) as conn:
            conn.execute(
                "INSERT INTO price_bar VALUES ('MOMO.BK', '2026-09-10', 9.5, 10.80, 9.4, 10.2, 1000000)"
            )

        nearest = js.find_nearest_resistance("MOMO.BK", current_price=10.0)
        self.assertAlmostEqual(nearest, 10.80)

        levels = js.calculate_sizing_and_levels(price=10.0, symbol="MOMO.BK", suggested_stop=9.50)
        # 10.0 + 0.5 * 1.1 = 10.55 <= 10.80 <= 11.0 (default 2.0R)
        self.assertAlmostEqual(levels["target"], 10.80)
        self.assertIn("Resistance Pivot", levels["target_note"])

    def test_jules_ratchet_risk_halving_and_breakeven_tiers(self):
        """Verify 3-tier asymmetric ratchet: [0.85, -0.35] and [1.15, 0.10] prevent round-trips."""
        jf.execute_buy(
            symbol="RATCH.BK",
            shares=200,
            entry=45.00,
            stop=42.50,  # risk_per_share = 2.50
            target=51.25,
            thesis="Testing 3-tier asymmetric MFE protection",
        )
        # Step 1: Price reaches +0.90R (47.25) -> hits [0.85, -0.35] -> stop moves to 45.00 - 0.35*2.50 = 44.125 -> floor SET tick 44.00
        with patch("update_marks._now_iso", return_value="2026-09-15T09:15:00+00:00"):
            with patch("update_marks._fetch_price", return_value=47.25):
                update_marks.update_all()
        pos1 = paper_trade.list_positions(status_filter="open")[0]
        self.assertGreater(pos1["stop_price"], 42.50)
        self.assertLessEqual(pos1["stop_price"], 44.25)

        # Step 2: Price reaches +1.20R (48.00) -> hits [1.15, 0.10] -> stop moves to BE+1 tick (>= 45.25)
        with patch("update_marks._now_iso", return_value="2026-09-15T09:30:00+00:00"):
            with patch("update_marks._fetch_price", return_value=48.00):
                update_marks.update_all()
        pos2 = paper_trade.list_positions(status_filter="open")[0]
        self.assertGreaterEqual(pos2["stop_price"], 45.25)

    def test_day5_profit_lock_trail(self):
        """Day 5+ with >= +0.5R profit must raise stop to +0.25R; Day 3 must not."""
        trade = paper_trade.open_position(
            symbol="NVDA",
            market="US",
            shares=2,
            entry=100.0,
            stop=90.0,  # risk_per_share = 10.0
            target=125.0,
            source="jules_ai",
            portfolio="jules",
        )
        with sqlite3.connect(self.test_db) as conn:
            conn.execute(
                "UPDATE paper_trade SET entry_at=? WHERE id=?",
                ("2026-09-10T14:00:00+00:00", trade["id"]),
            )
            conn.commit()

        # Day 3 at 106.0 (+0.60R) -> should NOT trigger profit lock
        with patch("update_marks._now_iso", return_value="2026-09-13T15:00:00+00:00"):
            with patch("update_marks._fetch_price", return_value=106.0):
                update_marks.update_all()
        pos_d3 = paper_trade.list_positions(status_filter="open")[0]
        self.assertAlmostEqual(pos_d3["stop_price"], 90.0)

        # Day 5 at 106.0 (+0.60R) -> raises stop to 100.0 + 10.0 * 0.25 = 102.50
        with patch("update_marks._now_iso", return_value="2026-09-15T15:00:00+00:00"):
            with patch("update_marks._fetch_price", return_value=106.0):
                update_marks.update_all()
        pos_d5 = paper_trade.list_positions(status_filter="open")[0]
        self.assertAlmostEqual(pos_d5["stop_price"], 102.50)

    def test_us_market_override_max_hold_days_10(self):
        """US jules_ai closes on time stop at Day 10 while TH stays open at Day 10."""
        us_trade = paper_trade.open_position(
            symbol="AMD",
            market="US",
            shares=2,
            entry=100.0,
            stop=90.0,
            target=125.0,
            source="jules_ai",
            portfolio="jules",
        )
        th_trade = paper_trade.open_position(
            symbol="KBANK.BK",
            market="TH",
            shares=100,
            entry=100.0,
            stop=90.0,
            target=125.0,
            source="jules_ai",
            portfolio="jules",
        )
        with sqlite3.connect(self.test_db) as conn:
            conn.execute(
                "UPDATE paper_trade SET entry_at=? WHERE id IN (?, ?)",
                ("2026-09-01T14:00:00+00:00", us_trade["id"], th_trade["id"]),
            )
            conn.commit()

        # Seed MFE = 104.0 (+0.4R) on Day 2 so velocity_stall_days=8 does not preempt max_hold_days
        with patch("update_marks._now_iso", return_value="2026-09-03T15:00:00+00:00"):
            with patch("update_marks._fetch_price", return_value=104.0):
                update_marks.update_all()

        # Day 10 at -0.6R (94.0): US max_hold_days=10 closes; TH max_hold_days=12 stays open
        with patch("update_marks._now_iso", return_value="2026-09-11T15:00:00+00:00"):
            with patch("update_marks._fetch_price", return_value=94.0):
                update_marks.update_all()

        open_syms = [p["symbol"] for p in paper_trade.list_positions(status_filter="open")]
        closed_syms = [p["symbol"] for p in paper_trade.list_positions(status_filter="closed")]
        self.assertIn("AMD", closed_syms)
        self.assertIn("KBANK.BK", open_syms)


if __name__ == "__main__":
    unittest.main()
