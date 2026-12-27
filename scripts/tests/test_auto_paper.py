from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from scripts import auto_paper, signal_ledger


def _register(
    conn: sqlite3.Connection,
    signal_id: str = "sig_a",
    symbol: str = "AAPL",
    score: float = 80,
    signal_date: str = "2026-07-01",
    entry: float = 100,
    stop: float | None = None,
    target: float | None = None,
    source: str = "vcp-screener",
    payload: dict | None = None,
    market: str | None = None,
) -> None:
    signal_ledger.register_signal(
        conn,
        signal_ledger.SignalRecord(
            signal_id=signal_id,
            symbol=symbol,
            market=market or signal_ledger.infer_market(symbol),
            source_skill=source,
            signal_date=signal_date,
            raw_score=score,
            entry_price=entry,
            stop_price=stop,
            target_price=target,
            payload=payload,
        ),
    )


def test_eligible_signals_derives_missing_risk(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(conn)
        config = auto_paper.AutoPaperConfig(
            market="US", min_score=70, as_of=date(2026, 7, 1), dry_run=True
        )

        candidates = auto_paper.eligible_signals(conn, config)

    assert len(candidates) == 1
    assert candidates[0]["entry"] == 100
    assert candidates[0]["stop"] == 92
    assert candidates[0]["target"] == 116


def test_source_rules_cap_stop_and_target(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(
            conn,
            source="thai-swing-momentum",
            entry=100,
            stop=94,
            target=112,
        )
        config = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            as_of=date(2026, 7, 1),
            dry_run=True,
            source_rules={"thai-swing-momentum": {"target_r": 0.9, "stop_pct_cap": 4.0}},
        )

        candidates = auto_paper.eligible_signals(conn, config)

    assert len(candidates) == 1
    assert candidates[0]["stop"] == 96
    assert candidates[0]["target"] == 103.6


def test_source_rules_clamp_minimum_stop_distance(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(
            conn,
            source="thai-swing-dip",
            entry=100,
            stop=98,  # Only 2% risk, would suffer fee drag and noise
            target=104,
        )
        config = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            as_of=date(2026, 7, 1),
            dry_run=True,
            source_rules={"thai-swing-dip": {"target_r": 2.0, "stop_pct_min": 4.5}},
        )

        candidates = auto_paper.eligible_signals(conn, config)

    assert len(candidates) == 1
    # Clamped to 4.5% risk distance
    assert candidates[0]["stop"] == 95.5
    # Target recalculated as entry + risk * target_r = 100 + 4.5 * 2.0 = 109.0
    assert candidates[0]["target"] == 109.0


def test_preserve_signal_plan_keeps_screener_execution_plan(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(
            conn,
            source="thai-swing-dip",
            signal_date="2026-07-10",
            entry=5.15,
            stop=5.0,
            target=5.45,
            market="TH",
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
            preserve_signal_plan=True,
        )

        candidates = auto_paper.eligible_signals(conn, config)

    assert len(candidates) == 1
    assert candidates[0]["stop"] == 5.0
    assert candidates[0]["target"] == 5.45


def test_risk_sizing_uses_account_risk_in_board_lots(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(conn, entry=10, stop=9, target=12)
        config = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            as_of=date(2026, 7, 1),
            account_size=100_000,
            risk_per_trade_pct=0.5,
            max_position_pct=10,
            board_lot_size=100,
        )

        candidates = auto_paper.eligible_signals(conn, config)

    assert candidates[0]["shares"] == 500
    assert candidates[0]["initial_risk"] == 500
    assert candidates[0]["position_value"] == 5_000


def test_portfolio_heat_blocks_candidate_above_budget(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        import sys

        sys.path.insert(0, str(auto_paper.PAPER_SCRIPT_DIR))
        try:
            import paper_trade

            conn.executescript(paper_trade.SCHEMA)
            conn.execute(
                """INSERT INTO paper_trade
                   (symbol, market, side, status, entry_price, entry_at, shares,
                    stop_price, target_price, initial_risk)
                   VALUES ('OPEN', 'US', 'long', 'open', 10, '2026-07-01T00:00:00+00:00',
                           100, 9, 12, 1900)"""
            )
        finally:
            if str(auto_paper.PAPER_SCRIPT_DIR) in sys.path:
                sys.path.remove(str(auto_paper.PAPER_SCRIPT_DIR))
        _register(conn, entry=10, stop=9, target=12)
        config = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            as_of=date(2026, 7, 1),
            account_size=100_000,
            risk_per_trade_pct=0.5,
            max_position_pct=10,
            max_portfolio_heat_pct=2,
            board_lot_size=100,
        )

        candidates = auto_paper.eligible_signals(conn, config)
        diagnostics = auto_paper.explain_candidates(conn, config)

    assert candidates == []
    assert any("portfolio heat" in reason for reason in diagnostics["skipped"][0]["reasons"])


def test_replacement_review_identifies_weaker_open_position(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        import sys

        sys.path.insert(0, str(auto_paper.PAPER_SCRIPT_DIR))
        try:
            import paper_trade

            conn.executescript(paper_trade.SCHEMA)
            conn.execute(
                """INSERT INTO paper_trade
                   (symbol, market, side, status, entry_price, entry_at, shares,
                    stop_price, target_price, initial_risk, source_score, unrealized_r, days_held)
                   VALUES ('WEAK', 'US', 'long', 'open', 10, '2026-07-01T00:00:00+00:00',
                           100, 9, 12, 100, 72, -0.2, 2)"""
            )
        finally:
            if str(auto_paper.PAPER_SCRIPT_DIR) in sys.path:
                sys.path.remove(str(auto_paper.PAPER_SCRIPT_DIR))
        _register(
            conn, signal_id="sig_strong", symbol="STRONG", score=90, entry=10, stop=9, target=12
        )
        config = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            max_open_positions=1,
            replacement_min_score_gap=10,
            replacement_max_unrealized_r=0.25,
            as_of=date(2026, 7, 1),
        )

        review = auto_paper.replacement_review(conn, config)

    assert review["review_required"] is True
    assert review["proposals"][0]["candidate"]["symbol"] == "STRONG"
    assert review["proposals"][0]["review_position"]["symbol"] == "WEAK"


def test_thai_prices_are_rounded_to_valid_set_ticks(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        signal_ledger.register_signal(
            conn,
            signal_ledger.SignalRecord(
                signal_id="sig_th_tick",
                symbol="WHAUP.BK",
                market="TH",
                source_skill="thai-swing-momentum",
                signal_date="2026-07-10",
                raw_score=90,
                entry_price=7.52,
                stop_price=7.21,
                target_price=7.79,
            ),
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
        )

        candidates = auto_paper.eligible_signals(conn, config)

    assert len(candidates) == 1
    assert candidates[0]["entry"] == 7.55
    assert candidates[0]["stop"] == 7.2
    assert candidates[0]["target"] == 7.75


def test_thai_auto_paper_blocks_after_market_close(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        signal_ledger.register_signal(
            conn,
            signal_ledger.SignalRecord(
                signal_id="sig_th_closed",
                symbol="PTT.BK",
                market="TH",
                source_skill="thai-swing-dip",
                signal_date="2026-07-10",
                raw_score=90,
                entry_price=30,
                stop_price=29,
                target_price=31,
            ),
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 10, 30, tzinfo=timezone.utc),
        )

        candidates = auto_paper.eligible_signals(conn, config)
        diagnostics = auto_paper.explain_candidates(conn, config)

    assert candidates == []
    assert diagnostics["skipped"][0]["reasons"] == ["market closed for new TH entries"]


def test_source_rule_can_raise_score_and_reduce_signal_age(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        signal_ledger.register_signal(
            conn,
            signal_ledger.SignalRecord(
                signal_id="sig_momo_low",
                symbol="MOMO.BK",
                market="TH",
                source_skill="thai-swing-momentum",
                signal_date="2026-07-09",
                raw_score=82,
                entry_price=5,
                stop_price=4.8,
                target_price=5.2,
            ),
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            max_age_days=10,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
            source_rules={"thai-swing-momentum": {"min_score": 85, "max_age_days": 0}},
        )

        diagnostics = auto_paper.explain_candidates(conn, config)

    reasons = diagnostics["skipped"][0]["reasons"]
    assert "score 82.0 < source minimum 85" in reasons
    assert "age 1d > source maximum 0d" in reasons


def test_run_auto_paper_dry_run_does_not_open(tmp_path: Path) -> None:
    calls = []

    def fake_open(**kwargs):
        calls.append(kwargs)
        return {"id": 123}

    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(conn)
        config = auto_paper.AutoPaperConfig(
            market="US", min_score=70, as_of=date(2026, 7, 1), dry_run=True
        )
        result = auto_paper.run_auto_paper(conn, config, open_fn=fake_open)
        links = conn.execute("SELECT * FROM signal_paper_link").fetchall()

    assert result["eligible"] == 1
    assert result["opened"] == 0
    assert calls == []
    assert links == []


def test_run_auto_paper_execute_links_signal(tmp_path: Path) -> None:
    calls = []

    def fake_open(**kwargs):
        calls.append(kwargs)
        return {"id": 123}

    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(conn)
        config = auto_paper.AutoPaperConfig(
            market="US", min_score=70, as_of=date(2026, 7, 1), dry_run=False
        )
        result = auto_paper.run_auto_paper(conn, config, open_fn=fake_open)
        second = auto_paper.run_auto_paper(conn, config, open_fn=fake_open)
        links = conn.execute("SELECT * FROM signal_paper_link").fetchall()

    assert result["opened"] == 1
    assert second["eligible"] == 0
    assert len(calls) == 1
    assert calls[0]["symbol"] == "AAPL"
    assert calls[0]["stop"] == 92
    assert len(links) == 1
    assert links[0]["paper_trade_id"] == 123


def test_eligible_signals_dedupes_same_symbol_within_batch(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(
            conn,
            signal_id="sig_a_new",
            symbol="AAPL",
            score=82,
            signal_date="2026-07-02",
        )
        _register(
            conn,
            signal_id="sig_a_old",
            symbol="AAPL",
            score=82,
            signal_date="2026-07-01",
        )
        _register(
            conn,
            signal_id="sig_m",
            symbol="MSFT",
            score=80,
            signal_date="2026-07-01",
        )
        config = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            max_new_positions=3,
            as_of=date(2026, 7, 2),
            dry_run=True,
        )

        candidates = auto_paper.eligible_signals(conn, config)
        diagnostics = auto_paper.explain_candidates(conn, config)

    assert [row["symbol"] for row in candidates] == ["AAPL", "MSFT"]
    skipped = {row["signal_id"]: row["reasons"] for row in diagnostics["skipped"]}
    assert "symbol already selected this run" in skipped["sig_a_old"]


def test_high_score_override_can_exceed_soft_open_cap(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        import sys

        sys.path.insert(0, str(auto_paper.PAPER_SCRIPT_DIR))
        try:
            import paper_trade

            conn.executescript(paper_trade.SCHEMA)
            conn.execute(
                """INSERT INTO paper_trade
                   (symbol, market, side, status, entry_price, entry_at, shares,
                    stop_price, target_price, initial_risk)
                   VALUES ('MSFT', 'US', 'long', 'open', 100, '2026-07-01T00:00:00+00:00',
                           1, 95, 110, 5)"""
            )
        finally:
            if str(auto_paper.PAPER_SCRIPT_DIR) in sys.path:
                sys.path.remove(str(auto_paper.PAPER_SCRIPT_DIR))
        _register(conn, signal_id="sig_high", symbol="AAPL", score=90, signal_date="2026-07-01")
        _register(conn, signal_id="sig_normal", symbol="NVDA", score=80, signal_date="2026-07-01")
        config = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            max_open_positions=1,
            high_score_override_min=85,
            max_open_positions_with_override=2,
            as_of=date(2026, 7, 1),
            dry_run=True,
        )

        candidates = auto_paper.eligible_signals(conn, config)

    assert [row["symbol"] for row in candidates] == ["AAPL"]


def test_stale_signal_is_not_eligible(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(conn, signal_date="2026-05-25")
        config = auto_paper.AutoPaperConfig(
            market="US", min_score=70, max_age_days=10, as_of=date(2026, 7, 1)
        )

        candidates = auto_paper.eligible_signals(conn, config)

    assert candidates == []


def test_explain_candidates_reports_selected_and_skipped_reasons(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(conn, signal_id="sig_top", symbol="AAPL", score=80, signal_date="2026-07-01")
        _register(conn, signal_id="sig_low", symbol="MSFT", score=60, signal_date="2026-07-01")
        _register(conn, signal_id="sig_old", symbol="NVDA", score=90, signal_date="2026-05-01")
        config = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            max_age_days=10,
            max_new_positions=1,
            as_of=date(2026, 7, 1),
        )

        diagnostics = auto_paper.explain_candidates(conn, config)

    assert [row["symbol"] for row in diagnostics["selected"]] == ["AAPL"]
    skipped = {row["symbol"]: row["reasons"] for row in diagnostics["skipped"]}
    assert any("score 60.0 < 70" in reason for reason in skipped["MSFT"])
    assert any("age" in reason for reason in skipped["NVDA"])


def test_dynamic_decision_blocks_repeated_loss_during_cooldown(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        import sys

        sys.path.insert(0, str(auto_paper.PAPER_SCRIPT_DIR))
        try:
            import paper_trade

            conn.executescript(paper_trade.SCHEMA)
            conn.execute(
                """INSERT INTO paper_trade
                   (symbol, market, side, status, entry_price, entry_at, shares,
                    stop_price, target_price, initial_risk, exit_at, realized_r,
                    gross_realized_pnl)
                   VALUES ('KCC.BK', 'TH', 'long', 'closed_stop', 3.02,
                           '2026-07-23T05:00:00+00:00', 1000, 2.94, 3.08, 80,
                           '2026-07-23T06:00:00+00:00', -1.1, -80)"""
            )
        finally:
            if str(auto_paper.PAPER_SCRIPT_DIR) in sys.path:
                sys.path.remove(str(auto_paper.PAPER_SCRIPT_DIR))
        _register(
            conn,
            signal_id="sig_kcc_repeat",
            symbol="KCC.BK",
            score=85.5,
            signal_date="2026-07-24",
            entry=2.94,
            stop=2.86,
            target=3.08,
            source="thai-swing-dip",
            payload={
                "price": 2.94,
                "rsi": 40.7,
                "rsi_weekly": 62.2,
                "sma20": 3.107,
                "sma50": 2.9304,
                "perf_1m": -6.96,
                "perf_3m": 52.3,
                "volume": 1_154_601,
                "avg_volume": 344_215.3,
            },
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 24),
            now=datetime(2026, 7, 24, 4, 0, tzinfo=timezone.utc),
            dynamic_decision=True,
        )

        diagnostics = auto_paper.explain_candidates(conn, config)
        candidates = auto_paper.eligible_signals(conn, config)

    assert candidates == []
    assert "symbol_cooldown_after_loss" in diagnostics["skipped"][0]["reasons"]


def test_dynamic_decision_passes_trace_to_open_fn(tmp_path: Path) -> None:
    calls = []

    def fake_open(**kwargs):
        calls.append(kwargs)
        return {"id": 987}

    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(
            conn,
            signal_id="sig_dynamic",
            symbol="TFG.BK",
            score=82,
            signal_date="2026-07-10",
            entry=10.2,
            stop=10.0,
            target=10.6,
            source="thai-swing-dip",
            payload={
                "price": 10.2,
                "rsi": 49.9,
                "rsi_weekly": 64.7,
                "sma20": 10.41,
                "sma50": 9.884,
                "perf_1m": 12.1,
                "perf_3m": 9.7,
                "volume": 27209943,
                "avg_volume": 14955373.5,
                "plan": {"entry": 10.2, "stop": 10.0, "target": 10.6},
            },
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
            dynamic_decision=True,
            preserve_signal_plan=True,
            dry_run=False,
        )

        result = auto_paper.run_auto_paper(conn, config, open_fn=fake_open)

    assert result["opened"] == 1
    assert calls[0]["decision_trace"]["version"] == "dynamic-v1"
    assert calls[0]["decision_trace"]["execution"]["preserve_signal_plan"] is True


def test_fingerprint_block_skips_weak_symbol_history(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        import sys

        sys.path.insert(0, str(auto_paper.PAPER_SCRIPT_DIR))
        try:
            import paper_trade

            conn.executescript(paper_trade.SCHEMA)
            for idx, realized_r in enumerate((-0.8, -0.5)):
                conn.execute(
                    """INSERT INTO paper_trade
                       (symbol, market, side, status, entry_price, entry_at, shares,
                        stop_price, target_price, initial_risk, source, realized_r)
                       VALUES ('LOSER.BK', 'TH', 'long', 'closed_stop', 10,
                               '2026-06-01T00:00:00+00:00', 100, 9, 12, 100,
                               'thai-swing-dip', ?)""",
                    (realized_r,),
                )
        finally:
            if str(auto_paper.PAPER_SCRIPT_DIR) in sys.path:
                sys.path.remove(str(auto_paper.PAPER_SCRIPT_DIR))

        _register(
            conn,
            signal_id="sig_loser",
            symbol="LOSER.BK",
            score=90,
            signal_date="2026-07-10",
            entry=10,
            stop=9,
            target=12,
            source="thai-swing-dip",
            market="TH",
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
            fingerprint_block=True,
            fingerprint_min_closed=2,
            fingerprint_min_win_rate=0.4,
            dry_run=True,
        )

        candidates = auto_paper.eligible_signals(conn, config)
        diagnostics = auto_paper.explain_candidates(conn, config)

    assert candidates == []
    assert any(
        str(reason).startswith("fingerprint_") for reason in diagnostics["skipped"][0]["reasons"]
    )


def test_source_max_new_per_run_limits_dip_quota(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(
            conn,
            signal_id="sig_dip_a",
            symbol="DIPA.BK",
            score=92,
            signal_date="2026-07-10",
            entry=10,
            stop=9,
            target=12,
            source="thai-swing-dip",
            market="TH",
        )
        _register(
            conn,
            signal_id="sig_dip_b",
            symbol="DIPB.BK",
            score=91,
            signal_date="2026-07-10",
            entry=10,
            stop=9,
            target=12,
            source="thai-swing-dip",
            market="TH",
        )
        _register(
            conn,
            signal_id="sig_mom",
            symbol="MOM.BK",
            score=88,
            signal_date="2026-07-10",
            entry=10,
            stop=9,
            target=12,
            source="thai-swing-momentum",
            market="TH",
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            max_new_positions=3,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
            fingerprint_block=False,
            source_rules={
                "thai-swing-dip": {"max_new_per_run": 1, "min_score": 85},
                "thai-swing-momentum": {"max_new_per_run": 1, "min_score": 80},
            },
            dry_run=True,
        )

        candidates = auto_paper.eligible_signals(conn, config)

    sources = [row["source_skill"] for row in candidates]
    assert sources.count("thai-swing-dip") == 1
    assert "thai-swing-momentum" in sources


def test_source_disabled_blocks_opens(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _register(
            conn,
            signal_id="sig_off",
            symbol="OFF.BK",
            score=95,
            signal_date="2026-07-10",
            entry=10,
            stop=9,
            target=12,
            source="thai-swing-dip",
            market="TH",
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
            fingerprint_block=False,
            source_rules={"thai-swing-dip": {"enabled": False}},
            dry_run=True,
        )
        diagnostics = auto_paper.explain_candidates(conn, config)

    assert diagnostics["selected"] == []
    assert "source_disabled" in diagnostics["skipped"][0]["reasons"]


def test_dynamic_atr_stop_clamping(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS price_bar (
                symbol TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
                PRIMARY KEY (symbol, date)
            )"""
        )
        for d in range(1, 21):
            dt = f"2026-06-{d:02d}" if d <= 10 else f"2026-07-{(d - 10):02d}"
            conn.execute(
                "INSERT INTO price_bar VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ATRTEST.BK", dt, 100.0, 102.0, 98.0, 100.0, 500000.0),
            )
        _register(
            conn,
            signal_id="sig_atr",
            symbol="ATRTEST.BK",
            score=90,
            signal_date="2026-07-10",
            entry=100.0,
            stop=90.0,
            target=120.0,
            source="thai-swing-momentum",
            market="TH",
        )
        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
            fingerprint_block=False,
            source_rules={
                "thai-swing-momentum": {
                    "use_dynamic_atr": True,
                    "atr_multiplier": 1.2,
                    "stop_pct_min": 5.0,
                    "stop_pct_cap": 6.5,
                    "target_r": 2.2,
                }
            },
            dry_run=True,
        )
        candidates = auto_paper.eligible_signals(conn, config)
        assert len(candidates) == 1
        assert candidates[0]["stop"] == 95.0
        assert candidates[0]["target"] == 111.0
        assert candidates[0]["decision_trace"]["entry_volume"] == 500000.0


def test_sector_rs_alignment_filter(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS price_bar (
                symbol TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
                PRIMARY KEY (symbol, date)
            )"""
        )
        for d in range(1, 22):
            dt = f"2026-06-{d:02d}" if d <= 11 else f"2026-07-{(d - 11):02d}"
            p_set = 1000.0 if d == 1 else 1050.0
            conn.execute(
                "INSERT INTO price_bar VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("^SET.BK", dt, p_set, p_set, p_set, p_set, 1000000.0),
            )
            pw = 100.0 if d == 1 else 90.0
            conn.execute(
                "INSERT INTO price_bar VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("WEAK.BK", dt, pw, pw, pw, pw, 1000000.0),
            )
            ps = 100.0 if d == 1 else 115.0
            conn.execute(
                "INSERT INTO price_bar VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("STRONG.BK", dt, ps, ps, ps, ps, 1000000.0),
            )

        _register(
            conn,
            signal_id="sig_weak",
            symbol="WEAK.BK",
            score=90,
            signal_date="2026-07-10",
            entry=90.0,
            stop=85.0,
            target=100.0,
            source="thai-swing-momentum",
            market="TH",
        )
        _register(
            conn,
            signal_id="sig_strong",
            symbol="STRONG.BK",
            score=89,
            signal_date="2026-07-10",
            entry=115.0,
            stop=108.0,
            target=130.0,
            source="thai-swing-momentum",
            market="TH",
        )

        config = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
            fingerprint_block=False,
            source_rules={
                "thai-swing-momentum": {
                    "use_sector_filter": True,
                    "min_sector_relative_return": -2.0,
                }
            },
            dry_run=True,
        )
        candidates = auto_paper.eligible_signals(conn, config)
        assert len(candidates) == 1
        assert candidates[0]["symbol"] == "STRONG.BK"

        diag = auto_paper.explain_candidates(conn, config)
        weak_diag = next(s for s in diag["skipped"] if s["symbol"] == "WEAK.BK")
        assert "weak_sector_rs" in weak_diag["reasons"]


def _seed_bars(
    conn: sqlite3.Connection,
    symbol: str,
    closes: list[float],
    *,
    start_date: str = "2026-06-01",
    volume: float = 2_000_000.0,
) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS price_bar (
            symbol TEXT NOT NULL,
            date TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            fetched_at TEXT NOT NULL,
            PRIMARY KEY (symbol, date)
        )"""
    )
    from datetime import timedelta

    base = date.fromisoformat(start_date)
    rows = []
    for i, c in enumerate(closes):
        dt = (base + timedelta(days=i)).isoformat()
        rows.append((symbol, dt, c, c * 1.01, c * 0.99, c, volume, "2026-07-10T00:00:00"))
    conn.executemany(
        "INSERT OR REPLACE INTO price_bar VALUES (?,?,?,?,?,?,?,?)",
        rows,
    )
    conn.commit()


def test_us_sector_rs_filter_against_spy(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _seed_bars(conn, "SPY", [500.0 + i * 0.8 for i in range(30)])
        _seed_bars(conn, "LEADER", [100.0 + i * 1.5 for i in range(30)])
        _seed_bars(conn, "LAGGARD", [100.0 - i * 0.5 for i in range(30)])
        _register(
            conn,
            signal_id="sig_lead",
            symbol="LEADER",
            score=85,
            signal_date="2026-06-30",
            entry=140.0,
            stop=133.0,
            target=154.0,
            market="US",
        )
        _register(
            conn,
            signal_id="sig_lag",
            symbol="LAGGARD",
            score=88,
            signal_date="2026-06-30",
            entry=85.0,
            stop=80.0,
            target=95.0,
            market="US",
        )
        cfg = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            as_of=date(2026, 6, 30),
            fingerprint_block=False,
            use_sector_filter=True,
            min_sector_relative_return=-2.0,
            dry_run=True,
        )
        cands = auto_paper.eligible_signals(conn, cfg)
        diag = auto_paper.explain_candidates(conn, cfg)

    assert [c["symbol"] for c in cands] == ["LEADER"]
    lag_skip = next(s for s in diag["skipped"] if s["symbol"] == "LAGGARD")
    assert "weak_sector_rs" in lag_skip["reasons"]


def test_th_sector_rs_falls_back_to_tdex(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _seed_bars(conn, "TDEX.BK", [10.0 + i * 0.05 for i in range(30)])
        _seed_bars(conn, "STRONG.BK", [50.0 + i * 0.9 for i in range(30)])
        _seed_bars(conn, "WEAK.BK", [50.0 - i * 0.4 for i in range(30)])
        assert auto_paper._check_sector_rs_alignment(
            conn, "STRONG.BK", date(2026, 6, 30), -2.0, market="TH"
        )
        assert not auto_paper._check_sector_rs_alignment(
            conn, "WEAK.BK", date(2026, 6, 30), -2.0, market="TH"
        )


def test_intelligence_filter_blocks_soe_and_local_earnings(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        conn.execute(
            "CREATE TABLE earnings_scan (symbol TEXT, checked_at TEXT, found_date TEXT, timing TEXT)"
        )
        conn.execute(
            "INSERT INTO earnings_scan VALUES (?, ?, ?, ?)",
            ("EARN", "2026-07-01T00:00:00", "2026-07-04", "bmo"),
        )
        conn.commit()
        _seed_bars(conn, "SAFE", [100.0 + i * 0.2 for i in range(30)], volume=500_000.0)
        _register(
            conn,
            signal_id="s_soe",
            symbol="PBR.A",
            score=90,
            signal_date="2026-07-01",
            entry=18.5,
            stop=17.5,
            target=21.0,
            market="US",
        )
        _register(
            conn,
            signal_id="s_earn",
            symbol="EARN",
            score=88,
            signal_date="2026-07-01",
            entry=100.0,
            stop=95.0,
            target=112.0,
            market="US",
        )
        _register(
            conn,
            signal_id="s_safe",
            symbol="SAFE",
            score=84,
            signal_date="2026-07-01",
            entry=106.0,
            stop=100.0,
            target=118.0,
            market="US",
        )
        cfg = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            as_of=date(2026, 7, 1),
            fingerprint_block=False,
            use_intelligence_filter=True,
            intelligence_allow_network=False,
            dry_run=True,
        )
        cands = auto_paper.eligible_signals(conn, cfg)
        diag = auto_paper.explain_candidates(conn, cfg)

    assert [c["symbol"] for c in cands] == ["SAFE"]
    soe_skip = next(s for s in diag["skipped"] if s["symbol"] == "PBR.A")
    earn_skip = next(s for s in diag["skipped"] if s["symbol"] == "EARN")
    assert any(r.startswith("intelligence:") for r in soe_skip["reasons"])
    assert any(r.startswith("intelligence:") for r in earn_skip["reasons"])


def test_nvdr_filter_blocks_th_bull_trap_and_allows_accumulation(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        conn.execute(
            """CREATE TABLE nvdr_flow (
                symbol TEXT NOT NULL,
                date TEXT NOT NULL,
                buy_vol INTEGER,
                sell_vol INTEGER,
                net_vol INTEGER,
                buy_val REAL,
                sell_val REAL,
                net_val REAL,
                nvdr_ratio REAL,
                fetched_at TEXT NOT NULL,
                PRIMARY KEY (symbol, date)
            )"""
        )
        conn.executemany(
            "INSERT INTO nvdr_flow VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                ("TRAP", "2026-07-10", 1000, 5000, -4000, 5e6, 25e6, -20e6, 25.0, "2026-07-10"),
                ("ACCUM", "2026-07-10", 5000, 1000, 4000, 25e6, 5e6, 20e6, 20.0, "2026-07-10"),
            ],
        )
        conn.commit()
        # Both stocks rallied > 0.5% on last bar
        _seed_bars(conn, "TRAP.BK", [10.0] * 28 + [10.0, 10.3])
        _seed_bars(conn, "ACCUM.BK", [10.0] * 28 + [10.0, 10.3])
        _register(
            conn,
            signal_id="s_trap",
            symbol="TRAP.BK",
            score=90,
            signal_date="2026-07-10",
            entry=10.3,
            stop=9.7,
            target=11.5,
            market="TH",
        )
        _register(
            conn,
            signal_id="s_accum",
            symbol="ACCUM.BK",
            score=85,
            signal_date="2026-07-10",
            entry=10.3,
            stop=9.7,
            target=11.5,
            market="TH",
        )
        cfg = auto_paper.AutoPaperConfig(
            market="TH",
            min_score=70,
            as_of=date(2026, 7, 10),
            now=datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc),
            fingerprint_block=False,
            use_nvdr_filter=True,
            dry_run=True,
        )
        cands = auto_paper.eligible_signals(conn, cfg)
        diag = auto_paper.explain_candidates(conn, cfg)

    assert [c["symbol"] for c in cands] == ["ACCUM.BK"]
    trap_skip = next(s for s in diag["skipped"] if s["symbol"] == "TRAP.BK")
    assert "nvdr_bull_trap" in trap_skip["reasons"]


def test_bar_enrichment_and_require_confirmation_features(tmp_path: Path) -> None:
    with signal_ledger.connect(tmp_path / "db.sqlite") as conn:
        _seed_bars(
            conn,
            "ENRICH",
            [100.0 + i * 0.4 for i in range(70)],
            start_date="2026-04-20",
        )
        _register(
            conn,
            signal_id="s_enrich",
            symbol="ENRICH",
            score=82,
            signal_date="2026-07-01",
            entry=127.6,
            stop=121.0,
            target=141.0,
            payload={},
            market="US",
        )
        _register(
            conn,
            signal_id="s_empty",
            symbol="NOHIST",
            score=86,
            signal_date="2026-07-01",
            entry=50.0,
            stop=47.0,
            target=56.0,
            payload={},
            market="US",
        )
        cfg = auto_paper.AutoPaperConfig(
            market="US",
            min_score=70,
            as_of=date(2026, 7, 1),
            fingerprint_block=False,
            dynamic_decision=True,
            enrich_features_from_bars=True,
            require_confirmation_features=True,
            dry_run=True,
        )
        cands = auto_paper.eligible_signals(conn, cfg)
        diag = auto_paper.explain_candidates(conn, cfg)

    assert [c["symbol"] for c in cands] == ["ENRICH"]
    assert cands[0]["decision_trace"]["features"]["confirmation_score"] is not None
    empty_skip = next(s for s in diag["skipped"] if s["symbol"] == "NOHIST")
    assert "missing_confirmation_features" in empty_skip["reasons"]
