"""Unit tests for scripts/run_market_scan.py."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dashboard import app as dashboard_app  # noqa: E402
from scripts import run_market_scan  # noqa: E402


def _make_usable_snapshot(market: str = "US") -> dict:
    return {
        "market": market,
        "breadth": {
            "composite_score": 62.5,
            "zone": "Healthy",
            "metadata": {"market": market},
        },
        "vcp": {"candidates": [], "metadata": {"market": market}},
        "exposure": {"recommendation": {"posture": "NORMAL", "max_exposure_pct": 75}},
    }


def test_run_scan_bundles_fresh_files_and_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    reports_dir = tmp_path / "reports"
    root_dir = tmp_path / "root"
    bundle_dir = tmp_path / "bundle"
    reports_dir.mkdir()
    root_dir.mkdir()

    # Pre-existing stale file written well before scan starts.
    stale_report = reports_dir / "old_report_2025-01-01.json"
    stale_report.write_text("{}", encoding="utf-8")
    old_ts = time.time() - 3600
    os.utime(stale_report, (old_ts, old_ts))

    monkeypatch.setattr(dashboard_app, "REPORTS_DIR", str(reports_dir))
    monkeypatch.setattr(dashboard_app, "ROOT_DIR", str(root_dir))
    monkeypatch.setattr(
        dashboard_app,
        "_build_primary_tasks",
        lambda market: [(["python", "fake_breadth.py"], 30, None)],
    )
    monkeypatch.setattr(
        dashboard_app,
        "resolve_latest_exposure_breadth",
        lambda market: str(root_dir / "market_breadth_2026-12-23.json"),
    )
    monkeypatch.setattr(
        dashboard_app,
        "build_exposure_cmd",
        lambda mb, market: ["python", "calculate_exposure.py"],
    )
    monkeypatch.setattr(dashboard_app, "latest_file", lambda pattern, market: None)

    def fake_run(cmd, timeout=300, extra_env=None):
        script = os.path.basename(cmd[1])
        if script == "fake_breadth.py":
            (root_dir / "market_breadth_2026-12-23.json").write_text(
                json.dumps({"composite_score": 62.5}), encoding="utf-8"
            )
            (reports_dir / "vcp_screener_2026-12-23.json").write_text(
                json.dumps({"candidates": []}), encoding="utf-8"
            )
        return {"cmd": script, "ok": True, "returncode": 0, "out": "", "err": "", "elapsed": 0.1}

    monkeypatch.setattr(run_market_scan, "_run_subprocess", fake_run)
    monkeypatch.setattr(
        dashboard_app, "_collect_snapshot", lambda market: _make_usable_snapshot(market)
    )

    manifest = run_market_scan.run_scan("US", bundle_dir, max_workers=2)

    assert manifest["ok"] is True
    assert manifest["market"] == "US"
    assert manifest["report_files"] == ["vcp_screener_2026-12-23.json"]
    assert manifest["root_files"] == ["market_breadth_2026-12-23.json"]
    assert (bundle_dir / "manifest.json").exists()
    assert (bundle_dir / "snapshot_US.json").exists()
    assert (bundle_dir / "reports" / "vcp_screener_2026-12-23.json").exists()
    assert (bundle_dir / "root" / "market_breadth_2026-12-23.json").exists()
    assert not (bundle_dir / "reports" / "old_report_2025-01-01.json").exists()


def test_ingest_bundle_copies_files_and_persists_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    bundle_dir = tmp_path / "bundle"
    (bundle_dir / "reports").mkdir(parents=True)
    (bundle_dir / "root").mkdir(parents=True)

    snapshot = _make_usable_snapshot("US")
    (bundle_dir / "snapshot_US.json").write_text(json.dumps(snapshot), encoding="utf-8")
    (bundle_dir / "reports" / "vcp_screener_2026-12-23.json").write_text(
        json.dumps({"candidates": []}), encoding="utf-8"
    )
    (bundle_dir / "root" / "market_breadth_2026-12-23.json").write_text(
        json.dumps({"composite_score": 62.5}), encoding="utf-8"
    )
    (bundle_dir / "manifest.json").write_text(
        json.dumps(
            {
                "market": "US",
                "scanned_at": "2026-12-23T13:30:00Z",
                "ok": True,
                "snapshot_file": "snapshot_US.json",
            }
        ),
        encoding="utf-8",
    )

    dst_reports = tmp_path / "dst_reports"
    dst_root = tmp_path / "dst_root"
    dst_db = tmp_path / "state" / "market_cache.db"
    monkeypatch.setattr(dashboard_app, "REPORTS_DIR", str(dst_reports))
    monkeypatch.setattr(dashboard_app, "ROOT_DIR", str(dst_root))
    monkeypatch.setattr(dashboard_app, "DB_PATH", str(dst_db))
    monkeypatch.setattr(dashboard_app.hf_sync, "upload_db", lambda: None)

    summary = run_market_scan.ingest_bundle(bundle_dir, "US", skip_signal_pipeline=True)

    assert summary["status"] == "success"
    assert summary["market"] == "US"
    assert summary["run_at"] is not None
    assert summary["files_copied"] == 2
    assert (dst_reports / "vcp_screener_2026-12-23.json").exists()
    assert (dst_root / "market_breadth_2026-12-23.json").exists()
    runs = dashboard_app.db_list_runs("US", limit=5)
    assert summary["run_at"] in runs


def test_ingest_bundle_rejects_market_mismatch(tmp_path: Path):
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    (bundle_dir / "manifest.json").write_text(
        json.dumps({"market": "TH", "ok": True, "snapshot_file": "snapshot_TH.json"}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="mismatch"):
        run_market_scan.ingest_bundle(bundle_dir, "US", skip_signal_pipeline=True)


def test_ingest_bundle_skips_db_insert_on_failed_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    (bundle_dir / "snapshot_US.json").write_text(
        json.dumps({"market": "US", "breadth": None, "vcp": None}), encoding="utf-8"
    )
    (bundle_dir / "manifest.json").write_text(
        json.dumps({"market": "US", "ok": False, "snapshot_file": "snapshot_US.json"}),
        encoding="utf-8",
    )

    saved: list[str] = []
    monkeypatch.setattr(dashboard_app, "REPORTS_DIR", str(tmp_path / "r"))
    monkeypatch.setattr(dashboard_app, "ROOT_DIR", str(tmp_path / "root"))
    monkeypatch.setattr(dashboard_app, "DB_PATH", str(tmp_path / "state" / "market_cache.db"))
    monkeypatch.setattr(dashboard_app, "db_save_run", lambda m, d: saved.append(m) or "x")

    summary = run_market_scan.ingest_bundle(bundle_dir, "US", skip_signal_pipeline=True)

    assert summary["status"] == "failed"
    assert summary["run_at"] is None
    assert saved == []
