#!/usr/bin/env python3
"""Comprehensive Unit Tests for Jules Autonomous Decision Engine & Order Queue Safeguards."""

import json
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

import scripts.jules_fund as jf
import scripts.jules_trader as jt


class TestJulesTrader(unittest.TestCase):
    def setUp(self):
        self.unique_id = uuid.uuid4().hex[:8]
        self.test_dir = PROJECT_ROOT / "state" / f"test_jules_trader_{self.unique_id}"
        self.test_dir.mkdir(parents=True, exist_ok=True)
        self.test_db = self.test_dir / "test_market_cache.db"
        self.test_orders = self.test_dir / "orders"
        self.test_orders.mkdir(parents=True, exist_ok=True)
        self.test_processed = self.test_orders / "processed"
        self.test_processed.mkdir(parents=True, exist_ok=True)
        self.test_quarantine = self.test_orders / "quarantine"
        self.test_quarantine.mkdir(parents=True, exist_ok=True)
        self.test_staged = self.test_orders / "staged"
        self.test_staged.mkdir(parents=True, exist_ok=True)

        self.test_mission_file = self.test_dir / "today_mission.json"

        # Patch paths
        self.patch_pt_db = patch.object(paper_trade, "DB_PATH", self.test_db)
        self.patch_jf_db = patch.object(jf, "DB_PATH", self.test_db)
        self.patch_jt_db = patch.object(jt, "DB_PATH", self.test_db)
        self.patch_jf_pt_db = patch.object(jf.paper_trade, "DB_PATH", self.test_db)
        self.patch_jt_pt_db = patch.object(jt.paper_trade, "DB_PATH", self.test_db)

        self.patch_jf_orders = patch.object(jf, "ORDERS_DIR", self.test_orders)
        self.patch_jf_processed = patch.object(jf, "PROCESSED_ORDERS_DIR", self.test_processed)
        self.patch_jf_quarantine = patch.object(jf, "QUARANTINE_ORDERS_DIR", self.test_quarantine)

        self.patch_jt_orders = patch.object(jt, "ORDERS_DIR", self.test_orders)
        self.patch_jt_staged = patch.object(jt, "STAGED_ORDERS_DIR", self.test_staged)
        self.patch_jt_mission = patch.object(jt, "MISSION_JSON", self.test_mission_file)

        self.patch_pt_db.start()
        self.patch_jf_db.start()
        self.patch_jt_db.start()
        self.patch_jf_pt_db.start()
        self.patch_jt_pt_db.start()
        self.patch_jf_orders.start()
        self.patch_jf_processed.start()
        self.patch_jf_quarantine.start()
        self.patch_jt_orders.start()
        self.patch_jt_staged.start()
        self.patch_jt_mission.start()

        # Initialize schema
        with sqlite3.connect(self.test_db) as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS price_bar (
                    symbol TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL
                )"""
            )
        jt.init_decision_ledger(self.test_db)

    def tearDown(self):
        self.patch_pt_db.stop()
        self.patch_jf_db.stop()
        self.patch_jt_db.stop()
        self.patch_jf_pt_db.stop()
        self.patch_jt_pt_db.stop()
        self.patch_jf_orders.stop()
        self.patch_jf_processed.stop()
        self.patch_jf_quarantine.stop()
        self.patch_jt_orders.stop()
        self.patch_jt_staged.stop()
        self.patch_jt_mission.stop()
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_set_tick_ladder(self):
        """Verify SET tick ladder rules and discretization."""
        self.assertEqual(jt.round_to_set_tick(1.537, "up"), 1.54)
        self.assertEqual(jt.round_to_set_tick(1.537, "down"), 1.53)

        # 5.00 - 10.00 tick is 0.05
        self.assertEqual(jt.round_to_set_tick(8.87, "down"), 8.85)
        self.assertEqual(jt.round_to_set_tick(8.87, "up"), 8.90)

        # 10.00 - 25.00 tick is 0.10
        self.assertEqual(jt.round_to_set_tick(13.43, "down"), 13.40)
        self.assertEqual(jt.round_to_set_tick(13.43, "up"), 13.50)

    def test_idempotency_ledger(self):
        """Verify that calling run_autonomous_decision twice does not duplicate actions."""
        # Create dummy mission
        mission = {
            "candidates": [
                {
                    "symbol": "SPRC.BK",
                    "price": 13.40,
                    "stop": 12.90,
                    "target": 14.40,
                    "sector": "Energy Minerals",
                    "score": 75.0,
                    "highlights": "Refinery momentum",
                }
            ]
        }
        self.test_mission_file.write_text(json.dumps(mission), encoding="utf-8")

        with patch.object(
            jt,
            "get_latest_exposure_posture",
            return_value={"recommendation": "NORMAL", "exposure_ceiling_pct": 75},
        ):
            res1 = jt.run_autonomous_decision(market="TH")
            self.assertEqual(res1["status"], "ORDER_STAGED")
            self.assertEqual(res1["symbol"], "SPRC.BK")

            # Second run without force should return the existing decision without modifying files
            res2 = jt.run_autonomous_decision(market="TH")
            self.assertEqual(res2["status"], "ORDER_STAGED")
            self.assertEqual(res2["symbol"], "SPRC.BK")

    def test_idempotency_allows_intraday_cycle_after_prior_hold_cash(self):
        """Verify that a prior HOLD_CASH pass does not block an intraday cycle when posture improves."""
        mission = {
            "candidates": [
                {
                    "symbol": "SPRC.BK",
                    "price": 13.40,
                    "stop": 12.90,
                    "target": 14.40,
                    "sector": "Energy Minerals",
                    "score": 75.0,
                    "highlights": "Refinery momentum",
                }
            ]
        }
        self.test_mission_file.write_text(json.dumps(mission), encoding="utf-8")

        # Pass 1: Early pre-market run held cash due to CASH_PRIORITY
        with patch.object(
            jt,
            "get_latest_exposure_posture",
            return_value={"recommendation": "CASH_PRIORITY", "exposure_ceiling_pct": 10},
        ):
            res1 = jt.run_autonomous_decision(market="TH")
            self.assertEqual(res1["status"], "HOLD_CASH")

        # Pass 2: Intraday cycle (posture updated to NORMAL) -> allowed to stage order
        with patch.object(
            jt,
            "get_latest_exposure_posture",
            return_value={"recommendation": "NORMAL", "exposure_ceiling_pct": 75},
        ):
            res2 = jt.run_autonomous_decision(market="TH")
            self.assertEqual(res2["status"], "ORDER_STAGED")
            self.assertEqual(res2["symbol"], "SPRC.BK")

        # Pass 3: Once ORDER_STAGED, idempotency blocks duplicate orders
        res3 = jt.run_autonomous_decision(market="TH")
        self.assertEqual(res3["status"], "ORDER_STAGED")

    def test_circuit_breaker_consecutive_losses(self):
        """Verify that 3 consecutive closed losses halts trading."""
        # Insert 3 losing closed trades in paper_trade
        for i in range(1, 4):
            paper_trade.open_position(
                symbol=f"LOSS{i}.BK",
                market="TH",
                shares=100,
                entry=10.0,
                stop=9.0,
                target=12.0,
                portfolio="jules",
            )
            # Close with loss
            paper_trade.close_position(i, exit_price=9.0, status="closed_stop")

        allowed, risk_mult, reason = jt.check_circuit_breakers(market="TH")
        self.assertFalse(allowed)
        self.assertEqual(risk_mult, 0.0)
        self.assertIn("3 consecutive closed losses", reason)

        res = jt.run_autonomous_decision(force=True, market="TH")
        self.assertEqual(res["status"], "BLOCKED_CIRCUIT")

    def test_anti_correlation_sector_filter(self):
        """Verify that Jules rejects candidates in sectors already active in portfolio."""
        # Open an Energy position
        paper_trade.open_position(
            symbol="PTTEP.BK",
            market="TH",
            shares=100,
            entry=150.0,
            stop=140.0,
            target=170.0,
            portfolio="jules",
            decision_trace={"sector": "Energy Minerals"},
        )

        candidates = [
            {
                "symbol": "SPRC.BK",
                "price": 13.40,
                "stop": 12.90,
                "target": 14.40,
                "sector": "Energy Minerals",
                "score": 85.0,
            },
            {
                "symbol": "KCE.BK",
                "price": 65.00,
                "stop": 62.00,
                "target": 71.00,
                "sector": "Electronic Technology",
                "score": 75.0,
            },
        ]

        open_pos = paper_trade.list_positions(status_filter="open", portfolio="jules")
        # Ensure open_pos has sector populated
        open_pos[0]["sector"] = "Energy Minerals"

        winner, reason = jt.evaluate_and_select_trade(
            candidates=candidates,
            open_positions=open_pos,
            sector_mods={},
            equity=30000.0,
            cash=15000.0,
        )

        # SPRC should be skipped because Energy Minerals is active; KCE should be chosen!
        self.assertIsNotNone(winner)
        self.assertEqual(winner["symbol"], "KCE.BK")

    def test_dead_letter_quarantine_on_invalid_order(self):
        """Verify that invalid/failing orders are quarantined and do not cause infinite loops."""
        bad_order = self.test_orders / "buy_BAD.yaml"
        # Write invalid order: shares violation (15 shares not divisible by 100)
        import yaml

        bad_order.write_text(
            yaml.safe_dump({"action": "buy", "symbol": "BAD.BK", "shares": 15, "entry_price": 10.0})
        )

        results = jf.process_orders_queue(market="TH")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "error")

        # Original order file must be moved OUT of active orders dir
        self.assertFalse(bad_order.exists())

        # Must be in quarantine directory
        quarantined = list(self.test_quarantine.glob("buy_BAD_*"))
        self.assertTrue(len(quarantined) >= 1)
        # Error log must be written
        err_file = list(self.test_quarantine.glob("*.error.json"))
        self.assertTrue(len(err_file) >= 1)

    def test_chase_limit_guard(self):
        """Verify that orders where current market price exceeds chase limit (+1.0%) are rejected and quarantined."""
        order_path = self.test_orders / "buy_CHASE.yaml"
        import yaml

        order_path.write_text(
            yaml.safe_dump(
                {
                    "action": "buy",
                    "symbol": "CHASE.BK",
                    "shares": 100,
                    "entry_price": 10.00,
                    "stop_price": 9.50,
                    "target_price": 11.00,
                    "max_chase_pct": 0.01,
                }
            )
        )

        # Mock market price to 10.30 (+3.0% above 10.00 entry)
        with patch.object(jf, "_get_latest_price", return_value=10.30):
            results = jf.process_orders_queue(market="TH")

        self.assertEqual(results[0]["status"], "error")
        self.assertIn("Chase limit exceeded", results[0]["error"])
        # File should be quarantined
        self.assertFalse(order_path.exists())
        self.assertTrue(len(list(self.test_quarantine.glob("buy_CHASE_*"))) >= 1)

    def test_ttl_expiration_guard(self):
        """Verify that orders past their expires_at timestamp are rejected and quarantined."""
        order_path = self.test_orders / "buy_EXPIRED.yaml"
        import yaml

        past_time = "2026-09-17T01:00:00+00:00"  # in the past
        order_path.write_text(
            yaml.safe_dump(
                {
                    "action": "buy",
                    "symbol": "EXP.BK",
                    "shares": 100,
                    "entry_price": 10.00,
                    "stop_price": 9.50,
                    "target_price": 11.00,
                    "expires_at": past_time,
                }
            )
        )

        results = jf.process_orders_queue(market="TH")
        self.assertEqual(results[0]["status"], "error")
        self.assertIn("Order expired", results[0]["error"])
        self.assertFalse(order_path.exists())
        self.assertTrue(len(list(self.test_quarantine.glob("buy_EXPIRED_*"))) >= 1)

    def test_prudence_gate_reduce_only(self):
        """Verify that when exposure posture is REDUCE_ONLY, Jules decides to HOLD_CASH."""
        mission = {
            "candidates": [
                {
                    "symbol": "SPRC.BK",
                    "price": 13.40,
                    "stop": 12.90,
                    "target": 14.40,
                    "sector": "Energy Minerals",
                    "score": 75.0,
                }
            ]
        }
        self.test_mission_file.write_text(json.dumps(mission), encoding="utf-8")

        with patch.object(
            jt,
            "get_latest_exposure_posture",
            return_value={"recommendation": "REDUCE_ONLY", "exposure_ceiling_pct": 20},
        ):
            res = jt.run_autonomous_decision(force=True, market="TH")

        self.assertEqual(res["status"], "HOLD_CASH")
        self.assertIn("Prudence gate: holding 100% cash", res["reason"])

    def test_nvdr_bull_trap_rejection(self):
        """Verify that evaluate_and_select_trade rejects candidates with NVDR bull trap divergence."""
        candidates = [
            {
                "symbol": "TRAP.BK",
                "price": 10.0,
                "stop": 9.50,
                "target": 12.0,
                "sector": "Technology",
                "score": 80.0,
                "price_change_pct": 3.0,
            }
        ]
        from scripts.nvdr_flow_filter import NVDRAnalysis

        mock_nvdr = NVDRAnalysis(
            symbol="TRAP",
            status="DIVERGENCE_BULL_TRAP",
            is_bull_trap=True,
            score_modifier=-25.0,
            net_val_1d=-50_000_000.0,
            net_val_5d=-100_000_000.0,
            nvdr_pct_1d=25.0,
            details="Bull trap warning",
        )

        with patch("scripts.nvdr_flow_filter.analyze_nvdr_divergence", return_value=mock_nvdr):
            winner, reason = jt.evaluate_and_select_trade(
                candidates=candidates,
                open_positions=[],
                sector_mods={},
                equity=30000.0,
                cash=30000.0,
                market="TH",
            )

        self.assertIsNone(winner)
        self.assertIn("No candidates passed all risk", reason)

    def test_nvdr_accumulation_bonus(self):
        """Verify that evaluate_and_select_trade applies score bonus for NVDR accumulation."""
        candidates = [
            {
                "symbol": "ACCUM.BK",
                "price": 10.0,
                "stop": 9.50,
                "target": 12.0,
                "sector": "Technology",
                "score": 70.0,
                "price_change_pct": 1.5,
            }
        ]
        from scripts.nvdr_flow_filter import NVDRAnalysis

        mock_nvdr = NVDRAnalysis(
            symbol="ACCUM",
            status="ACCUMULATION",
            is_bull_trap=False,
            score_modifier=15.0,
            net_val_1d=60_000_000.0,
            net_val_5d=150_000_000.0,
            nvdr_pct_1d=30.0,
            details="Institutional accumulation confirmed",
        )

        with patch("scripts.nvdr_flow_filter.analyze_nvdr_divergence", return_value=mock_nvdr):
            winner, reason = jt.evaluate_and_select_trade(
                candidates=candidates,
                open_positions=[],
                sector_mods={},
                equity=30000.0,
                cash=30000.0,
                market="TH",
            )

        self.assertIsNotNone(winner)
        self.assertEqual(winner["symbol"], "ACCUM.BK")
        self.assertEqual(winner["final_score"], 85.0)  # 70.0 base + 15.0 nvdr bonus
        self.assertEqual(winner["nvdr_status"], "ACCUMULATION")
        self.assertEqual(winner["nvdr_bonus"], 15.0)

    def test_pilot_dip_buy_allowed_in_reduce_only(self):
        """Verify that DIP_BUY setups are allowed as Pilot orders during REDUCE_ONLY (ceiling > 20%)."""
        mission = {
            "market": "TH",
            "candidates": [
                {
                    "symbol": "MOM.BK",
                    "price": 10.0,
                    "stop": 9.40,
                    "target": 11.50,
                    "sector": "Industrial Services",
                    "source": "Thai Swing (MOMENTUM)",
                    "score": 85.0,
                },
                {
                    "symbol": "DIP.BK",
                    "price": 5.0,
                    "stop": 4.84,  # Tight 3.2% stop
                    "target": 5.30,
                    "sector": "Consumer Non-Durables",
                    "source": "Thai Swing (DIP_BUY)",
                    "score": 80.0,
                },
            ],
        }
        self.test_mission_file.write_text(json.dumps(mission), encoding="utf-8")

        with patch.object(
            jt,
            "get_latest_exposure_posture",
            return_value={"recommendation": "REDUCE_ONLY", "exposure_ceiling_pct": 37},
        ):
            res = jt.run_autonomous_decision(force=True, market="TH")

        # MOM.BK must be rejected because posture is REDUCE_ONLY; DIP.BK must be selected as pilot!
        self.assertEqual(res["status"], "ORDER_STAGED")
        self.assertEqual(res["symbol"], "DIP.BK")
        staged_files = list(self.test_staged.glob("JULES-TH-*-DIP.yaml"))
        self.assertTrue(len(staged_files) >= 1)

    def test_circuit_breaker_cooldown_expired_recovery_mode(self):
        """Verify that 3 consecutive losses past COOLDOWN_DAYS allows trading in recovery mode (0.75x)."""
        from datetime import datetime, timedelta, timezone

        exit_dt = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
        with patch("paper_trade.list_positions") as mock_list:
            mock_list.return_value = [
                {"id": 1, "realized_pnl": -100.0, "exit_at": exit_dt},
                {"id": 2, "realized_pnl": -100.0, "exit_at": exit_dt},
                {"id": 3, "realized_pnl": -100.0, "exit_at": exit_dt},
            ]
            allowed, risk_mult, reason = jt.check_circuit_breakers(market="TH")
            self.assertTrue(allowed)
            self.assertEqual(risk_mult, 0.75)
            self.assertIn("Cooldown expired", reason)

    def test_th_board_lot_minimum_rounding_for_valid_trade(self):
        """Verify that calculate_volatility_sizing allows 1 board lot (100 shares) when risk is within cap."""
        shares, est_cost = jt.calculate_volatility_sizing(
            price=51.00,
            stop=48.75,
            equity=29697.0,
            cash=29697.0,
            risk_mult=0.5,
            market="TH",
        )
        self.assertEqual(shares, 100)
        self.assertEqual(est_cost, 5100.0)

    def test_overbought_rsi_rejected(self):
        """Verify that candidates with RSI > 68.0 are rejected due to overbought chase limit."""
        cand = {
            "symbol": "CHASE.BK",
            "price": 10.0,
            "stop": 9.40,
            "target": 12.0,
            "sector": "Technology",
            "score": 85.0,
            "highlights": "RSI: 75.2 | Vol: 1.8x",
        }
        winner, reason = jt.evaluate_and_select_trade(
            candidates=[cand],
            open_positions=[],
            sector_mods={},
            equity=30000.0,
            cash=30000.0,
            market="TH",
        )
        self.assertIsNone(winner)
        self.assertIn("overbought chase limit", reason)

    def test_quant_gate_rejection_reversal_not_confirmed(self):
        """Verify that candidates with unconfirmed dip or falling knife are rejected by Quant gates."""
        cand = {
            "symbol": "KNIFE.BK",
            "price": 10.0,
            "stop": 9.40,
            "target": 12.0,
            "sector": "Technology",
            "score": 85.0,
            "source": "Thai Swing (DIP_BUY)",
            "perf_1m": -5.0,  # Falling knife: negative 1m return without support bounce
            "perf_3m": -12.0,
        }
        winner, reason = jt.evaluate_and_select_trade(
            candidates=[cand],
            open_positions=[],
            sector_mods={},
            equity=30000.0,
            cash=30000.0,
            market="TH",
            allow_only_dip_buy=True,
        )
        self.assertIsNone(winner)
        self.assertIn("reversal_not_confirmed", reason)

    def test_quant_gate_rejection_cooldown_active(self):
        """Verify that symbols stopped out recently are blocked by loss cooldown."""
        from datetime import datetime, timezone

        # Insert a recent loss for COOL.BK in the test paper_trade DB
        with sqlite3.connect(self.test_db) as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS paper_trade (
                    id INTEGER PRIMARY KEY, symbol TEXT, market TEXT, status TEXT,
                    realized_r REAL, exit_at TEXT
                )"""
            )
            conn.execute(
                """INSERT INTO paper_trade (symbol, market, status, realized_r, exit_at)
                   VALUES ('COOL.BK', 'TH', 'closed_stop', -1.1, ?)""",
                (datetime.now(timezone.utc).isoformat(),),
            )

        cand = {
            "symbol": "COOL.BK",
            "price": 10.0,
            "stop": 9.40,
            "target": 12.0,
            "sector": "Technology",
            "score": 88.0,
            "source": "Thai Swing (DIP_BUY)",
        }
        winner, reason = jt.evaluate_and_select_trade(
            candidates=[cand],
            open_positions=[],
            sector_mods={},
            equity=30000.0,
            cash=30000.0,
            market="TH",
        )
        self.assertIsNone(winner)
        self.assertIn("symbol_cooldown_after_loss", reason)

    def test_prudence_gate_narrow_reduce_only_cash_lockdown(self):
        """Verify that when market posture is REDUCE_ONLY with NARROW participation, Jules holds 100% cash."""
        mission = {
            "candidates": [
                {
                    "symbol": "DIP.BK",
                    "price": 5.0,
                    "stop": 4.70,
                    "target": 5.60,
                    "sector": "Technology",
                    "source": "Thai Swing (DIP_BUY)",
                    "score": 85.0,
                }
            ]
        }
        self.test_mission_file.write_text(json.dumps(mission), encoding="utf-8")

        with patch.object(
            jt,
            "get_latest_exposure_posture",
            return_value={
                "recommendation": "REDUCE_ONLY",
                "exposure_ceiling_pct": 23.0,
                "participation": "NARROW",
                "composite_score": 30.0,
            },
        ):
            res = jt.run_autonomous_decision(force=True, market="TH")

        self.assertEqual(res["status"], "HOLD_CASH")
        self.assertIn("Prudence gate: holding 100% cash", res["reason"])

    def test_decision_trace_attached_to_staged_order(self):
        """Verify that staged orders contain the Quant decision_trace."""
        mission = {
            "candidates": [
                {
                    "symbol": "GOOD.BK",
                    "price": 10.0,
                    "stop": 9.40,
                    "target": 12.0,
                    "sector": "Technology",
                    "source": "Thai Swing (MOMENTUM)",
                    "score": 85.0,
                }
            ]
        }
        self.test_mission_file.write_text(json.dumps(mission), encoding="utf-8")

        with patch.object(
            jt,
            "get_latest_exposure_posture",
            return_value={"recommendation": "NORMAL", "exposure_ceiling_pct": 75.0},
        ):
            res = jt.run_autonomous_decision(force=True, market="TH")

        self.assertEqual(res["status"], "ORDER_STAGED")
        self.assertEqual(res["symbol"], "GOOD.BK")
        staged_files = list(self.test_staged.glob("JULES-TH-*-GOOD.yaml"))
        self.assertTrue(len(staged_files) >= 1)
        import yaml

        order_data = yaml.safe_load(staged_files[0].read_text(encoding="utf-8"))
        self.assertIn("decision_trace", order_data)
        self.assertEqual(order_data["decision_trace"]["decision"], "open")
        self.assertTrue(order_data["decision_trace"]["gates"]["passed"])

    def test_get_latest_exposure_posture_filters_strictly_by_market(self):
        """TH must not read US posture files and US must read US posture files when present."""
        import os

        reports = self.test_dir / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        th_file = reports / "exposure_posture_TH_2026-11-17_100000.json"
        us_file = reports / "exposure_posture_US_2026-11-17_134000.json"
        th_file.write_text(
            json.dumps(
                {
                    "metadata": {"market": "TH"},
                    "recommendation": "NEW_ENTRY_ALLOWED",
                    "exposure_ceiling_pct": 65,
                }
            ),
            encoding="utf-8",
        )
        us_file.write_text(
            json.dumps(
                {
                    "metadata": {"market": "US"},
                    "recommendation": "CASH_PRIORITY",
                    "exposure_ceiling_pct": 10,
                }
            ),
            encoding="utf-8",
        )
        os.utime(th_file, None)
        os.utime(us_file, None)

        with patch.object(jt, "REPORTS_DIR", reports):
            th_posture = jt.get_latest_exposure_posture(market="TH")
            us_posture = jt.get_latest_exposure_posture(market="US")

        self.assertEqual(th_posture["recommendation"], "NEW_ENTRY_ALLOWED")
        self.assertEqual(th_posture["exposure_ceiling_pct"], 65)
        self.assertEqual(us_posture["recommendation"], "CASH_PRIORITY")
        self.assertEqual(us_posture["exposure_ceiling_pct"], 10)

    def test_prudence_gate_allows_pilot_dip_buy_when_reduce_only_ceiling_above_30_even_if_narrow(
        self,
    ):
        """REDUCE_ONLY with ceiling > 30% and score > 35 should allow Pilot DIP_BUY despite NARROW participation."""
        mission = {
            "market": "TH",
            "candidates": [
                {
                    "symbol": "PLANB.BK",
                    "price": 7.50,
                    "stop": 7.15,
                    "target": 8.20,
                    "sector": "Commercial Services",
                    "source": "Thai Swing (DIP_BUY)",
                    "score": 87.7,
                }
            ],
        }
        self.test_mission_file.write_text(json.dumps(mission), encoding="utf-8")

        with patch.object(
            jt,
            "get_latest_exposure_posture",
            return_value={
                "recommendation": "REDUCE_ONLY",
                "exposure_ceiling_pct": 38.0,
                "participation": "NARROW",
                "composite_score": 41.2,
                "inputs_provided": ["breadth", "uptrend", "regime", "sector"],
            },
        ):
            res = jt.run_autonomous_decision(force=True, market="TH")

        self.assertEqual(res["status"], "ORDER_STAGED")
        self.assertEqual(res["symbol"], "PLANB.BK")

    def test_round_to_set_tick_all_modes(self):
        """Verify SET tick rounding for nearest, floor, ceil, and legacy up/down."""
        # Price 44.75 is in 25-100 bracket (tick = 0.25)
        self.assertEqual(jt.round_to_set_tick(44.73, "nearest"), 44.75)
        self.assertEqual(jt.round_to_set_tick(44.73, "floor"), 44.50)
        self.assertEqual(jt.round_to_set_tick(44.73, "ceil"), 44.75)
        self.assertEqual(jt.round_to_set_tick(44.73, "down"), 44.50)
        self.assertEqual(jt.round_to_set_tick(44.73, "up"), 44.75)

    def test_step_set_ticks_boundary_transitions(self):
        """Verify stepping SET ticks up and down across bracket boundaries."""
        # 24.90 (tick 0.10) + 1 tick -> 25.00 (tick 0.25) + 1 tick -> 25.25
        self.assertEqual(jt.step_set_ticks(24.90, +1), 25.00)
        self.assertEqual(jt.step_set_ticks(24.90, +2), 25.25)
        # 25.25 - 1 tick -> 25.00 - 1 tick -> 24.90
        self.assertEqual(jt.step_set_ticks(25.25, -1), 25.00)
        self.assertEqual(jt.step_set_ticks(25.25, -2), 24.90)

    def test_compute_breakeven_stop_th(self):
        """Verify TH breakeven stop is quantized and guarantees >= entry + 1 SET tick."""
        # CENTEL.BK: entry 44.75, stop 42.25. 0.05R = 0.125 (smaller than tick 0.25)
        # Should be quantized up to entry + 1 tick = 45.00
        be_stop = jt.compute_breakeven_stop_th(44.75, 42.25, buffer_r=0.05)
        self.assertEqual(be_stop, 45.00)
        # Wide risk: entry 10.00, stop 5.00. 0.05R = 0.25 (tick for 10 is 0.10)
        # Entry + 0.25 = 10.25 -> quantized ceil = 10.30
        be_wide = jt.compute_breakeven_stop_th(10.00, 5.00, buffer_r=0.05)
        self.assertEqual(be_wide, 10.30)

    def test_reduce_only_allows_canslim_high_rs_vdu_pullback(self):
        """REDUCE_ONLY allows high-RS CANSLIM VDU pullback but still rejects CANSLIM breakouts."""
        canslim_breakout = {
            "symbol": "BRK.BK",
            "price": 45.0,
            "stop": 42.5,
            "target": 51.0,
            "sector": "Consumer Cyclical",
            "source": "CANSLIM Screener",
            "score": 82.0,
            "raw_features": {
                "n_component": {
                    "breakout_detected": True,
                    "distance_from_high_pct": -0.5,
                    "volume_ratio": 1.9,
                }
            },
        }
        canslim_vdu_pullback = {
            "symbol": "CENTEL.BK",
            "price": 45.0,
            "stop": 42.5,
            "target": 51.0,
            "sector": "Consumer Cyclical",
            "source": "CANSLIM Screener",
            "score": 79.6,
            "raw_features": {
                "c_component": {"score": 90},
                "n_component": {
                    "breakout_detected": False,
                    "distance_from_high_pct": -5.3,
                    "volume_ratio": 0.69,
                    "current_volume": 1_918_083,
                    "avg_volume": 2_771_090,
                },
                "s_component": {"up_down_ratio": 1.09},
                "l_component": {"rs_rank_percentile": 81, "rs_3m_return": 11.36},
            },
        }
        mission = {"market": "TH", "candidates": [canslim_breakout, canslim_vdu_pullback]}
        self.test_mission_file.write_text(json.dumps(mission), encoding="utf-8")

        with patch.object(
            jt,
            "get_latest_exposure_posture",
            return_value={
                "recommendation": "REDUCE_ONLY",
                "exposure_ceiling_pct": 31.0,
                "participation": "NARROW",
                "composite_score": 35.9,
            },
        ):
            res = jt.run_autonomous_decision(force=True, market="TH")

        self.assertEqual(res["status"], "ORDER_STAGED")
        self.assertEqual(res["symbol"], "CENTEL.BK")

    def test_momentum_weak_rsi_or_low_volume_rejected(self):
        """Pure MOMENTUM setups with RSI < 50 or volume ratio < 0.95x must be rejected."""
        weak_rsi = {
            "symbol": "WEAKRSI.BK",
            "price": 46.50,
            "stop": 44.25,
            "target": 52.00,
            "sector": "Transportation",
            "source": "Thai Swing (MOMENTUM)",
            "score": 75.9,
            "rsi": 47.3,
            "volume": 1_500_000,
            "avg_volume": 1_000_000,
            "highlights": "RSI: 47.3 | Vol: 1.5x",
        }
        low_vol = {
            "symbol": "LOWVOL.BK",
            "price": 46.50,
            "stop": 44.25,
            "target": 52.00,
            "sector": "Transportation",
            "source": "Thai Swing (MOMENTUM)",
            "score": 75.9,
            "rsi": 55.0,
            "volume": 800_000,
            "avg_volume": 1_000_000,
            "highlights": "RSI: 55.0 | Vol: 0.8x",
        }
        winner, reason = jt.evaluate_and_select_trade(
            candidates=[weak_rsi, low_vol],
            open_positions=[],
            sector_mods={},
            equity=30000.0,
            cash=30000.0,
            market="TH",
            allow_only_dip_buy=False,
        )
        self.assertIsNone(winner)
        self.assertIn("weak momentum", reason)
        self.assertIn("insufficient breakout volume", reason)

    def test_gap_down_breakdown_guard_quarantines_order(self):
        """Orders where live price gaps down >50% toward stop or <= stop must be quarantined."""
        import yaml

        # Case 1: Live price dropped >50% of entry->stop risk (entry 10.00, stop 9.00, live 9.40)
        order_weak = self.test_orders / "buy_WEAKOPEN.yaml"
        order_weak.write_text(
            yaml.safe_dump(
                {
                    "action": "buy",
                    "symbol": "WEAKOPEN.BK",
                    "shares": 100,
                    "entry_price": 10.00,
                    "stop_price": 9.00,
                    "target_price": 12.00,
                    "max_chase_pct": 0.01,
                }
            )
        )
        with patch.object(jf, "_get_latest_price", return_value=9.40):
            res_weak = jf.process_orders_queue(market="TH")
        self.assertEqual(res_weak[0]["status"], "error")
        self.assertIn("Opening weakness invalidated order", res_weak[0]["error"])
        self.assertFalse(order_weak.exists())

        # Case 2: Live price gapped down <= stop_price (entry 10.00, stop 9.00, live 8.95)
        order_gap = self.test_orders / "buy_GAPDOWN.yaml"
        order_gap.write_text(
            yaml.safe_dump(
                {
                    "action": "buy",
                    "symbol": "GAPDOWN.BK",
                    "shares": 100,
                    "entry_price": 10.00,
                    "stop_price": 9.00,
                    "target_price": 12.00,
                    "max_chase_pct": 0.01,
                }
            )
        )
        with patch.object(jf, "_get_latest_price", return_value=8.95):
            res_gap = jf.process_orders_queue(market="TH")
        self.assertEqual(res_gap[0]["status"], "error")
        self.assertIn("Gap-down breakdown invalidated order", res_gap[0]["error"])
        self.assertFalse(order_gap.exists())

    def test_stale_posture_falls_back_to_live_tv_breadth_not_normal(self):
        """Stale (>3d) posture file must NEVER silently fall back to NORMAL (75%); use live TV breadth."""
        import os
        import time

        reports = self.test_dir / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        stale_file = reports / "exposure_posture_US_2026-10-23_134000.json"
        stale_file.write_text(
            json.dumps(
                {
                    "market": "US",
                    "recommendation": "CASH_PRIORITY",
                    "exposure_ceiling_pct": 16,
                }
            ),
            encoding="utf-8",
        )
        old_ts = time.time() - (10 * 86400)
        os.utime(stale_file, (old_ts, old_ts))

        mock_breadth = {
            "total_stocks": 500,
            "pct_above_sma50": 44.4,
            "pct_above_sma200": 53.0,
            "new_52w_highs": 22,
            "new_52w_lows": 1,
        }
        with (
            patch.object(jt, "REPORTS_DIR", reports),
            patch("scripts.lib.tv_client.get_us_breadth", return_value=mock_breadth),
        ):
            posture = jt.get_latest_exposure_posture(market="US")

        self.assertEqual(posture["recommendation"], "REDUCE_ONLY")
        self.assertEqual(posture["exposure_ceiling_pct"], 40.0)
        self.assertEqual(posture["source"], "tv_breadth_fallback")
        self.assertGreaterEqual(posture["composite_score"], 40.0)

    def test_stale_posture_and_tv_failure_fails_safe_to_cash_priority(self):
        """If posture is stale/missing AND live TV breadth fails, fail safe to CASH_PRIORITY."""
        reports = self.test_dir / "empty_reports"
        reports.mkdir(parents=True, exist_ok=True)
        with (
            patch.object(jt, "REPORTS_DIR", reports),
            patch("scripts.lib.tv_client.get_us_breadth", side_effect=RuntimeError("TV down")),
        ):
            posture = jt.get_latest_exposure_posture(market="US")

        self.assertEqual(posture["recommendation"], "CASH_PRIORITY")
        self.assertEqual(posture["exposure_ceiling_pct"], 15.0)
        self.assertTrue(posture.get("stale_fallback"))

    def test_th_stale_posture_uses_live_thai_tv_breadth_fallback(self):
        """TH stale/missing posture must use live Thai TV breadth rather than assuming NORMAL."""
        reports = self.test_dir / "empty_reports_th"
        reports.mkdir(parents=True, exist_ok=True)
        mock_th_breadth = {
            "total_stocks": 600,
            "pct_above_sma50": 21.0,
            "pct_above_sma200": 32.0,
            "new_52w_highs": 5,
            "new_52w_lows": 40,
        }
        with (
            patch.object(jt, "REPORTS_DIR", reports),
            patch("scripts.lib.tv_client.get_thai_breadth", return_value=mock_th_breadth),
        ):
            posture = jt.get_latest_exposure_posture(market="TH")

        self.assertEqual(posture["recommendation"], "CASH_PRIORITY")
        self.assertEqual(posture["exposure_ceiling_pct"], 15.0)
        self.assertEqual(posture["source"], "tv_breadth_fallback")

    def test_calculate_order_expiry_after_hours_and_holidays(self):
        """After-hours staged orders roll forward to the next trading day opening cutoff."""
        from datetime import datetime, timezone

        # US after close on Thu Dec 31 2026 -> skips Fri Jan 1 holiday + weekend -> Mon Jan 4 15:00 UTC
        us_exp = jt.calculate_order_expiry(
            datetime(2026, 12, 31, 20, 30, tzinfo=timezone.utc), market="US"
        )
        self.assertEqual(us_exp, datetime(2027, 1, 4, 15, 0, tzinfo=timezone.utc))

        # TH after open cutoff on Wed Dec 30 2026 -> skips Dec 31 + Jan 1 + weekend -> Mon Jan 4 04:00 UTC
        th_exp = jt.calculate_order_expiry(
            datetime(2026, 12, 30, 6, 0, tzinfo=timezone.utc), market="TH"
        )
        self.assertEqual(th_exp, datetime(2027, 1, 4, 4, 0, tzinfo=timezone.utc))

    def test_holiday_guard_skips_staging_and_defers_queue(self):
        """Holiday guard skips staging in jules_trader and defers queue in jules_fund without quarantine."""
        from datetime import datetime, timezone

        import yaml

        holiday_dt = datetime(2027, 1, 1, 14, 0, tzinfo=timezone.utc)
        res = jt.run_autonomous_decision(market="US", now_dt=holiday_dt)
        self.assertEqual(res["status"], "HOLD_CASH")
        self.assertEqual(res.get("posture"), "MARKET_HOLIDAY")

        order_path = self.test_orders / "buy_HOLIDAY.yaml"
        order_path.write_text(
            yaml.safe_dump(
                {
                    "action": "buy",
                    "symbol": "NVDA",
                    "market": "US",
                    "shares": 1,
                    "entry_price": 120.0,
                    "stop_price": 112.0,
                    "target_price": 140.0,
                    "expires_at": "2027-01-04T15:00:00+00:00",
                }
            ),
            encoding="utf-8",
        )
        with patch.object(
            jf,
            "get_orders_dirs",
            return_value=(self.test_orders, self.test_processed, self.test_quarantine),
        ):
            q_res = jf.process_orders_queue(market="US", now_dt=holiday_dt)
        self.assertEqual(q_res, [])
        self.assertTrue(order_path.exists())
        self.assertEqual(list(self.test_quarantine.glob("buy_HOLIDAY*")), [])

    def test_fundamentals_contraction_rejected_and_growth_boosted(self):
        """Severe YoY earnings contraction (<-15%) is rejected; strong growth gets quality bonus."""
        from scripts import free_fundamentals as ff

        ff.init_fundamentals_table(self.test_db)
        ff.upsert_fundamentals(
            [
                {
                    "symbol": "BADFUND.BK",
                    "market": "TH",
                    "source": "yfinance",
                    "latest_period_end": "2026-09-30",
                    "eps_latest": 0.5,
                    "eps_yoy_pct": -22.0,
                    "rev_latest": 100.0,
                    "rev_yoy_pct": -10.0,
                    "net_income_latest": 50.0,
                    "net_income_yoy_pct": -22.0,
                    "eps_accelerating": False,
                    "quality_score": -5.0,
                    "fetched_at": "2026-12-31T00:00:00+00:00",
                },
                {
                    "symbol": "GOODFUND.BK",
                    "market": "TH",
                    "source": "yfinance",
                    "latest_period_end": "2026-09-30",
                    "eps_latest": 1.5,
                    "eps_yoy_pct": 30.0,
                    "rev_latest": 200.0,
                    "rev_yoy_pct": 20.0,
                    "net_income_latest": 150.0,
                    "net_income_yoy_pct": 30.0,
                    "eps_accelerating": True,
                    "quality_score": 7.0,
                    "fetched_at": "2026-12-31T00:00:00+00:00",
                },
            ],
            db_path=self.test_db,
        )
        cands = [
            {
                "symbol": "BADFUND.BK",
                "price": 10.0,
                "stop": 9.40,
                "target": 12.0,
                "sector": "Technology",
                "score": 85.0,
            },
            {
                "symbol": "GOODFUND.BK",
                "price": 10.0,
                "stop": 9.40,
                "target": 12.0,
                "sector": "Energy",
                "score": 75.0,
            },
        ]
        winner, _ = jt.evaluate_and_select_trade(
            candidates=cands,
            open_positions=[],
            sector_mods={},
            equity=30000.0,
            cash=30000.0,
            market="TH",
        )
        self.assertIsNotNone(winner)
        self.assertEqual(winner["symbol"], "GOODFUND.BK")
        self.assertAlmostEqual(winner["final_score"], 82.0)  # 75 + 7 bonus
        self.assertIsNotNone(winner.get("fundamentals"))

    def test_th_defensive_mode_gates_earnings_and_rs(self):
        """TH defensive mode rejects negative YoY earnings and weak 20d RS vs SET."""
        from scripts import free_fundamentals as ff

        ff.init_fundamentals_table(self.test_db)
        ff.upsert_fundamentals(
            [
                {
                    "symbol": "NEGEPS.BK",
                    "market": "TH",
                    "source": "yfinance",
                    "latest_period_end": "2026-09-30",
                    "eps_latest": 0.9,
                    "eps_yoy_pct": -5.0,
                    "rev_yoy_pct": 0.0,
                    "net_income_yoy_pct": -5.0,
                    "eps_accelerating": False,
                    "quality_score": -2.0,
                    "fetched_at": "2026-12-31T00:00:00+00:00",
                },
                {
                    "symbol": "LEAD.BK",
                    "market": "TH",
                    "source": "yfinance",
                    "latest_period_end": "2026-09-30",
                    "eps_latest": 1.2,
                    "eps_yoy_pct": 12.0,
                    "rev_yoy_pct": 10.0,
                    "net_income_yoy_pct": 12.0,
                    "eps_accelerating": True,
                    "quality_score": 4.0,
                    "fetched_at": "2026-12-31T00:00:00+00:00",
                },
            ],
            db_path=self.test_db,
        )
        from datetime import date, timedelta

        start_d = date(2026, 10, 1)
        with sqlite3.connect(self.test_db) as conn:
            for i in range(55):
                d = (start_d + timedelta(days=i)).isoformat()
                # Benchmark flat at 100
                conn.execute(
                    "INSERT INTO price_bar VALUES ('^SET.BK', ?, 100, 101, 99, 100, 1000)", (d,)
                )
                # WEAKRS down -1% over 20d (priced around 10.0)
                w_close = 10.1 - (i * 0.004)
                conn.execute(
                    "INSERT INTO price_bar VALUES ('WEAKRS.BK', ?, ?, ?, ?, ?, 1000)",
                    (d, w_close, w_close + 0.1, w_close - 0.1, w_close),
                )
                # LEAD up steadily over 55d (+5% over last 20d, above SMA50, expanding volume)
                l_close = 9.00 + (i * 0.0185)
                l_vol = 2000 if i == 54 else 1000
                conn.execute(
                    "INSERT INTO price_bar VALUES ('LEAD.BK', ?, ?, ?, ?, ?, ?)",
                    (d, l_close, l_close + 0.1, l_close - 0.1, l_close, l_vol),
                )
            conn.commit()

        cands = [
            {
                "symbol": "NEGEPS.BK",
                "price": 10.0,
                "stop": 9.40,
                "target": 12.0,
                "sector": "Bank",
                "score": 85.0,
            },
            {
                "symbol": "WEAKRS.BK",
                "price": 10.0,
                "stop": 9.40,
                "target": 12.0,
                "sector": "Food",
                "score": 85.0,
            },
            {
                "symbol": "LEAD.BK",
                "price": 10.0,
                "stop": 9.40,
                "target": 12.0,
                "sector": "Tech",
                "source": "Thai Swing (MOMENTUM)",
                "score": 78.0,
                "rsi": 58.0,
                "perf_3m": 12.0,
            },
        ]
        winner, reason = jt.evaluate_and_select_trade(
            candidates=cands,
            open_positions=[],
            sector_mods={},
            equity=30000.0,
            cash=30000.0,
            market="TH",
            defensive_mode=True,
        )
        self.assertIsNotNone(winner, reason)
        self.assertEqual(winner["symbol"], "LEAD.BK")
        self.assertGreaterEqual(winner["rs_20d"], 2.0)

    def test_calibrated_prior_wired_into_decision_engine(self):
        """Verify calibrated prior from ledger_calibration_table is passed to evaluate_signal."""
        fake_table = {
            "total_samples": 25,
            "by_source": {
                "thai-swing-momentum": {
                    "__all__": {"sample_size": 25, "win_rate": 0.64, "avg_theoretical_r": 0.45}
                }
            },
        }
        captured = {}

        def _spy_eval(ctx):
            captured.update(ctx)
            return {
                "decision": "open",
                "components": {"decision_score": 82.0, "expected_net_r": 0.25},
                "gates": {"passed": True, "failed": []},
            }

        with (
            patch(
                "scripts.expectancy_calibrator.ledger_calibration_table", return_value=fake_table
            ),
            patch("scripts.decision_engine.evaluate_signal", side_effect=_spy_eval),
        ):
            winner, _ = jt.evaluate_and_select_trade(
                candidates=[
                    {
                        "symbol": "CAL.BK",
                        "price": 10.0,
                        "stop": 9.40,
                        "target": 12.0,
                        "sector": "Tech",
                        "source": "thai-swing-momentum",
                        "score": 80.0,
                    }
                ],
                open_positions=[],
                sector_mods={},
                equity=30000.0,
                cash=30000.0,
                market="TH",
            )
        self.assertIsNotNone(winner)
        self.assertTrue(captured.get("use_calibrated_prior"))
        self.assertEqual(captured["calibrated_prior"]["win_rate"], 0.64)


if __name__ == "__main__":
    unittest.main()
