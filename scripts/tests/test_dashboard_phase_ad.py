"""Tests for Phase A (US market_top_detector task) and Phase D (/api/signal-results diagnostics)."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def test_us_primary_tasks_include_free_market_top_detector() -> None:
    from dashboard import app as dash_app

    tasks = dash_app._build_primary_tasks("US")
    cmds = [t[0] for t in tasks]
    mt_cmds = [c for c in cmds if any("market_top_detector.py" in str(x) for x in c)]
    assert len(mt_cmds) == 1
    assert "--use-yf" in mt_cmds[0]
    assert "--static-basket" in mt_cmds[0]


def test_api_signal_results_exposes_auto_paper_skip_summary(tmp_path: Path) -> None:
    from dashboard import app as dash_app

    fake_diag = {
        "regime": {"recommendation": "REDUCE_ONLY"},
        "skipped": [
            {"symbol": "AAA", "reasons": ["score_below_min", "earnings_risk"]},
            {"symbol": "BBB", "reasons": ["score_below_min"]},
        ],
    }
    client = dash_app.app.test_client()
    with (
        patch.object(dash_app, "DB_PATH", str(tmp_path / "test.db")),
        patch.object(dash_app, "paper_stats", return_value={"total": 0, "by_source": {}}),
        patch.object(dash_app, "_read_thesis_summary", return_value={"count": 0}),
        patch.object(dash_app.auto_paper, "eligible_signals", return_value=[]),
        patch.object(dash_app.auto_paper, "explain_candidates", return_value=fake_diag),
        patch.object(
            dash_app.auto_paper,
            "replacement_review",
            return_value={"review_required": False, "proposals": []},
        ),
    ):
        resp = client.get("/api/signal-results?market=US")
    assert resp.status_code == 200
    data = resp.get_json()
    ap = data["auto_paper"]
    assert ap["regime"] == {"recommendation": "REDUCE_ONLY"}
    assert len(ap["skipped"]) == 2
    assert ap["skip_reason_counts"] == {"score_below_min": 2, "earnings_risk": 1}
