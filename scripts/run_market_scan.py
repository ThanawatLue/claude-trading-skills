#!/usr/bin/env python3
"""Run heavy market scans off-VM (e.g. GitHub Actions) and ingest bundles on GCP VM.

Usage:
    # On GitHub Actions runner (7 GB RAM, zero cost on public repos):
    python scripts/run_market_scan.py scan --market US --out /tmp/scan_bundle_US

    # On GCP e2-micro VM (lightweight copy + SQLite persist + signal follow-up):
    python scripts/run_market_scan.py ingest --bundle /tmp/scan_bundle_US --market US
"""

from __future__ import annotations

import argparse
import concurrent.futures
import glob
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from dashboard import app as dashboard_app  # noqa: E402
from dashboard.services.market_data import annotate_snapshot, normalize_market  # noqa: E402

ROOT_OUTPUT_PATTERNS = (
    "market_breadth_*.json",
    "market_breadth_*.md",
    "canslim_screener_*.json",
    "canslim_screener_*.md",
)


def _run_subprocess(
    cmd: list[str],
    timeout: int = 300,
    extra_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Execute a single scanner subprocess and return structured status metadata."""
    start_t = time.time()
    env = {**dashboard_app._SUBPROCESS_ENV, **(extra_env or {})}
    script_name = os.path.basename(cmd[1]) if len(cmd) > 1 else os.path.basename(cmd[0])
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=dashboard_app.BASE_DIR,
            timeout=timeout,
            env=env,
        )
        elapsed = round(time.time() - start_t, 1)
        return {
            "cmd": script_name,
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "out": proc.stdout[-1000:],
            "err": proc.stderr[-1500:],
            "elapsed": elapsed,
        }
    except subprocess.TimeoutExpired:
        return {
            "cmd": script_name,
            "ok": False,
            "returncode": -1,
            "out": "",
            "err": f"Timeout after {timeout}s",
            "elapsed": round(time.time() - start_t, 1),
        }
    except Exception as exc:  # pragma: no cover - defensive fallback
        return {
            "cmd": script_name,
            "ok": False,
            "returncode": -1,
            "out": "",
            "err": str(exc),
            "elapsed": round(time.time() - start_t, 1),
        }


def _collect_fresh_files(started_at: float) -> tuple[list[Path], list[Path]]:
    """Return report and root output files written during the current scan."""
    cutoff = started_at - 1.0
    report_files: list[Path] = []
    reports_dir = Path(dashboard_app.REPORTS_DIR)
    if reports_dir.exists():
        for ext in ("*.json", "*.md"):
            for path in sorted(reports_dir.glob(ext)):
                if path.is_file() and path.stat().st_mtime >= cutoff:
                    report_files.append(path)

    root_files: list[Path] = []
    root_dir = Path(dashboard_app.ROOT_DIR)
    seen: set[Path] = set()
    for pattern in ROOT_OUTPUT_PATTERNS:
        for match in sorted(glob.glob(str(root_dir / pattern))):
            path = Path(match)
            if path not in seen and path.is_file() and path.stat().st_mtime >= cutoff:
                seen.add(path)
                root_files.append(path)

    return report_files, root_files


def _build_dependent_tasks(
    market: str,
    account_size: str,
    risk_pct: str,
    target_r: str,
) -> tuple[list[tuple[list[str], int, dict[str, str] | None]], list[dict[str, Any]]]:
    """Build Phase 2 dependent planner tasks reusing dashboard app helpers."""
    tasks: list[tuple[list[str], int, dict[str, str] | None]] = []
    skipped_logs: list[dict[str, Any]] = []

    latest_mb = dashboard_app.resolve_latest_exposure_breadth(market)
    if latest_mb:
        tasks.append((dashboard_app.build_exposure_cmd(latest_mb, market), 90, None))
    else:
        skipped_logs.append(
            {
                "cmd": "calculate_exposure.py",
                "ok": False,
                "out": "",
                "err": "No market breadth output found — run market breadth analyzer first",
                "elapsed": 0.0,
            }
        )

    latest_vcp = dashboard_app.latest_file(
        os.path.join(dashboard_app.REPORTS_DIR, "vcp_screener_*.json"), market
    )
    if latest_vcp:
        tasks.append(
            (
                [
                    sys.executable,
                    os.path.join(
                        dashboard_app.BASE_DIR,
                        "skills",
                        "breakout-trade-planner",
                        "scripts",
                        "plan_breakout_trades.py",
                    ),
                    "--input",
                    latest_vcp,
                    "--account-size",
                    account_size,
                    "--risk-pct",
                    risk_pct,
                    "--target-r-multiple",
                    target_r,
                    "--output-dir",
                    dashboard_app.REPORTS_DIR,
                ],
                90,
                None,
            )
        )
    else:
        skipped_logs.append(
            {
                "cmd": "plan_breakout_trades.py",
                "ok": False,
                "out": "",
                "err": "No VCP screener output found",
                "elapsed": 0.0,
            }
        )

    return tasks, skipped_logs


def _extract_snapshot_symbols(snapshot: dict[str, Any], *, max_symbols: int = 25) -> list[str]:
    """Extract deduplicated candidate symbols from a scan snapshot in priority order."""
    seen: set[str] = set()
    out: list[str] = []

    def _add_rows(rows: Any) -> None:
        if not isinstance(rows, list):
            return
        for item in rows:
            if not isinstance(item, dict):
                continue
            raw = item.get("symbol") or item.get("ticker")
            if not raw:
                continue
            sym = str(raw).upper().strip()
            if sym and sym not in seen:
                seen.add(sym)
                out.append(sym)
                if len(out) >= max_symbols:
                    return

    vcp = snapshot.get("vcp")
    if isinstance(vcp, dict):
        for key in ("candidates", "results", "signals"):
            _add_rows(vcp.get(key))
            if len(out) >= max_symbols:
                return out

    canslim = snapshot.get("canslim")
    if isinstance(canslim, dict):
        for key in ("results", "candidates", "signals"):
            _add_rows(canslim.get(key))
            if len(out) >= max_symbols:
                return out

    thai_swing = snapshot.get("thai_swing")
    if isinstance(thai_swing, dict):
        for key in ("dip_buy", "momentum"):
            _add_rows(thai_swing.get(key))
            if len(out) >= max_symbols:
                return out

    return out


def _fetch_bundle_fundamentals(symbols: list[str], market: str) -> list[dict[str, Any]]:
    """Fetch free fundamentals off-VM (SEC EDGAR for US, yfinance for TH)."""
    if not symbols:
        return []
    from scripts import free_fundamentals

    mkt = normalize_market(market)
    cik_map: dict[str, str] = {}
    if mkt == "US":
        try:
            cik_map = free_fundamentals.load_sec_cik_map()
        except Exception:
            cik_map = {}

    records: list[dict[str, Any]] = []
    for sym in symbols:
        rec = None
        try:
            if mkt == "US" and not sym.endswith(".BK"):
                if cik_map:
                    rec = free_fundamentals.fetch_sec_edgar_fundamentals(sym, cik_map=cik_map)
                    time.sleep(0.15)
                if rec is None:
                    rec = free_fundamentals.fetch_yfinance_fundamentals(sym, market="US")
            else:
                rec = free_fundamentals.fetch_yfinance_fundamentals(sym, market="TH")
        except Exception:
            rec = None
        if rec is not None:
            records.append(rec)
    return records


def run_scan(
    market: str,
    out_dir: Path,
    max_workers: int = 4,
    account_size: str = "50000",
    risk_pct: str = "0.5",
    target_r: str = "2.0",
) -> dict[str, Any]:
    """Execute Phase 1 & Phase 2 scanners and bundle fresh artifacts for VM ingest."""
    market = normalize_market(market)
    started_at = time.time()
    scanned_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if out_dir.exists():
        shutil.rmtree(out_dir)
    bundle_reports = out_dir / "reports"
    bundle_root = out_dir / "root"
    bundle_reports.mkdir(parents=True, exist_ok=True)
    bundle_root.mkdir(parents=True, exist_ok=True)

    task_log: list[dict[str, Any]] = []
    primary_tasks = dashboard_app._build_primary_tasks(market)
    print(
        f"[scan:{market}] Phase 1 starting ({len(primary_tasks)} tasks, max_workers={max_workers})",
        flush=True,
    )

    if primary_tasks:
        workers = max(1, min(max_workers, len(primary_tasks)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(_run_subprocess, cmd, timeout, env): cmd
                for cmd, timeout, env in primary_tasks
            }
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                task_log.append(result)
                status_tag = "OK" if result["ok"] else "FAIL"
                err_note = (
                    f" err={result['err'].splitlines()[-1][:140]}"
                    if not result["ok"] and result["err"]
                    else ""
                )
                print(
                    f"[scan:{market}] [Phase 1] {result['cmd']} {status_tag} ({result['elapsed']}s){err_note}",
                    flush=True,
                )

    dependent_tasks, skipped_logs = _build_dependent_tasks(
        market, account_size=account_size, risk_pct=risk_pct, target_r=target_r
    )
    task_log.extend(skipped_logs)
    for skipped in skipped_logs:
        print(
            f"[scan:{market}] [Phase 2] {skipped['cmd']} SKIP ({skipped['err']})",
            flush=True,
        )

    if dependent_tasks:
        print(
            f"[scan:{market}] Phase 2 starting ({len(dependent_tasks)} tasks)",
            flush=True,
        )
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=max(1, min(2, len(dependent_tasks)))
        ) as executor:
            futures = {
                executor.submit(_run_subprocess, cmd, timeout, env): cmd
                for cmd, timeout, env in dependent_tasks
            }
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                task_log.append(result)
                status_tag = "OK" if result["ok"] else "FAIL"
                err_note = (
                    f" err={result['err'].splitlines()[-1][:140]}"
                    if not result["ok"] and result["err"]
                    else ""
                )
                print(
                    f"[scan:{market}] [Phase 2] {result['cmd']} {status_tag} ({result['elapsed']}s){err_note}",
                    flush=True,
                )

    raw_snapshot = dashboard_app._collect_snapshot(market)
    snapshot = dashboard_app._clean_nan(annotate_snapshot(raw_snapshot, market))
    ok = dashboard_app._run_success(snapshot, market)

    snapshot_filename = f"snapshot_{market}.json"
    (out_dir / snapshot_filename).write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    fundamentals_file: str | None = None
    fundamentals_count = 0
    candidate_symbols = _extract_snapshot_symbols(snapshot, max_symbols=25)
    if candidate_symbols:
        try:
            fund_records = _fetch_bundle_fundamentals(candidate_symbols, market)
            if fund_records:
                fundamentals_file = f"fundamentals_{market}.json"
                fundamentals_count = len(fund_records)
                (out_dir / fundamentals_file).write_text(
                    json.dumps(fund_records, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
        except Exception as exc:  # pragma: no cover - never fail market scan bundle
            print(
                f"[scan:{market}] Warning: off-VM fundamentals bundle skipped ({exc})",
                file=sys.stderr,
                flush=True,
            )

    fresh_reports, fresh_root = _collect_fresh_files(started_at)
    copied_reports: list[str] = []
    for path in fresh_reports:
        shutil.copy2(path, bundle_reports / path.name)
        copied_reports.append(path.name)

    copied_root: list[str] = []
    for path in fresh_root:
        shutil.copy2(path, bundle_root / path.name)
        copied_root.append(path.name)

    elapsed_total = round(time.time() - started_at, 1)
    manifest: dict[str, Any] = {
        "market": market,
        "scanned_at": scanned_at,
        "elapsed_seconds": elapsed_total,
        "ok": ok,
        "snapshot_file": snapshot_filename,
        "fundamentals_file": fundamentals_file,
        "fundamentals_count": fundamentals_count,
        "report_files": copied_reports,
        "root_files": copied_root,
        "tasks_total": len(task_log),
        "tasks_ok": sum(1 for item in task_log if item.get("ok")),
        "log": task_log,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"[scan:{market}] Done ok={ok} elapsed={elapsed_total}s "
        f"tasks={manifest['tasks_ok']}/{manifest['tasks_total']} "
        f"reports={len(copied_reports)} root={len(copied_root)}",
        flush=True,
    )
    return manifest


def ingest_bundle(
    bundle_dir: Path,
    market: str,
    skip_signal_pipeline: bool = False,
) -> dict[str, Any]:
    """Copy a scanned bundle into the dashboard directories and persist it to SQLite."""
    market = normalize_market(market)
    manifest_path = bundle_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Bundle manifest not found: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_market = normalize_market(manifest.get("market", market))
    if manifest_market != market:
        raise ValueError(
            f"Bundle market mismatch: expected {market}, manifest has {manifest_market}"
        )

    snapshot_name = manifest.get("snapshot_file") or f"snapshot_{market}.json"
    snapshot_path = bundle_dir / snapshot_name
    if not snapshot_path.exists():
        raise FileNotFoundError(f"Bundle snapshot not found: {snapshot_path}")

    reports_dst = Path(dashboard_app.REPORTS_DIR)
    root_dst = Path(dashboard_app.ROOT_DIR)
    reports_dst.mkdir(parents=True, exist_ok=True)
    root_dst.mkdir(parents=True, exist_ok=True)
    Path(dashboard_app.DB_PATH).parent.mkdir(parents=True, exist_ok=True)

    files_copied: list[str] = []
    bundle_reports = bundle_dir / "reports"
    if bundle_reports.exists():
        for src in sorted(bundle_reports.iterdir()):
            if src.is_file():
                shutil.copy2(src, reports_dst / src.name)
                files_copied.append(f"reports/{src.name}")

    bundle_root = bundle_dir / "root"
    if bundle_root.exists():
        for src in sorted(bundle_root.iterdir()):
            if src.is_file():
                shutil.copy2(src, root_dst / src.name)
                files_copied.append(src.name)

    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    annotated = dashboard_app._clean_nan(annotate_snapshot(snapshot, market))
    is_success = bool(manifest.get("ok")) and dashboard_app._run_success(annotated, market)

    run_at: str | None = None
    if is_success:
        run_at = dashboard_app.db_save_run(market, annotated)
        status = "success"
    else:
        status = "failed"
        print(
            f"[ingest:{market}] Warning: bundle marked unsuccessful; skipping DB insert.",
            file=sys.stderr,
            flush=True,
        )

    fundamentals_upserted = 0
    fund_name = manifest.get("fundamentals_file") or f"fundamentals_{market}.json"
    fund_path = bundle_dir / fund_name
    if is_success and fund_path.exists():
        try:
            from scripts import free_fundamentals

            fund_records = json.loads(fund_path.read_text(encoding="utf-8"))
            if isinstance(fund_records, list) and fund_records:
                fundamentals_upserted = free_fundamentals.upsert_fundamentals(
                    fund_records, db_path=dashboard_app.DB_PATH
                )
        except Exception as exc:  # pragma: no cover - keep scan ingest resilient
            print(
                f"[ingest:{market}] Warning: fundamentals upsert failed ({exc})",
                file=sys.stderr,
                flush=True,
            )

    signal_pipeline: dict[str, Any] | None = None
    if not skip_signal_pipeline and is_success:
        signal_pipeline = dashboard_app.run_signal_pipeline_followup(market)

    dashboard_app.cleanup_old_files(keep_count=2)
    dashboard_app.clean_unsuccessful_db_runs()

    summary = {
        "status": status,
        "market": market,
        "run_at": run_at,
        "scanned_at": manifest.get("scanned_at"),
        "files_copied": len(files_copied),
        "fundamentals_upserted": fundamentals_upserted,
        "signal_pipeline": signal_pipeline,
    }
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Off-VM market scan runner and VM bundle ingester."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser(
        "scan", help="Run scanners and package outputs into a bundle."
    )
    scan_parser.add_argument("--market", required=True, choices=["US", "TH", "us", "th"])
    scan_parser.add_argument("--out", required=True, type=Path)
    scan_parser.add_argument("--max-workers", type=int, default=4)
    scan_parser.add_argument("--account-size", default="50000")
    scan_parser.add_argument("--risk-pct", default="0.5")
    scan_parser.add_argument("--target-r", default="2.0")

    ingest_parser = subparsers.add_parser("ingest", help="Ingest a scan bundle into dashboard DB.")
    ingest_parser.add_argument("--bundle", required=True, type=Path)
    ingest_parser.add_argument("--market", required=True, choices=["US", "TH", "us", "th"])
    ingest_parser.add_argument("--skip-signal-pipeline", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "scan":
        manifest = run_scan(
            market=args.market,
            out_dir=args.out,
            max_workers=args.max_workers,
            account_size=args.account_size,
            risk_pct=args.risk_pct,
            target_r=args.target_r,
        )
        return 0 if manifest.get("ok") else 1

    if args.command == "ingest":
        summary = ingest_bundle(
            bundle_dir=args.bundle,
            market=args.market,
            skip_signal_pipeline=args.skip_signal_pipeline,
        )
        return 0 if summary.get("status") == "success" else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
