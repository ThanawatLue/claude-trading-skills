"""Daily signal maintenance pipeline.

This orchestrates the evidence loop after market analysis has produced new
theses/signals:

1. optionally trigger the dashboard analysis endpoint
2. ingest thesis files into the signal ledger
3. update forward outcomes from cached price bars
4. run auto-paper in dry-run or execute mode according to config
5. write a compact daily report

The default config is deliberately conservative: analysis is not triggered and
auto-paper runs as a dry-run preview only.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from trading_core.clock import isoformat_seconds
from trading_core.config import resolve_execution_mode
from trading_core.jobs import JobRunStore

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import auto_paper, auto_paper_gates, expectancy_calibrator, signal_ledger
from scripts.fee_model import effective_transaction_cost_bps

DEFAULT_CONFIG_PATH = PROJECT_ROOT / "state" / "automation_config.yaml"
DEFAULT_REPORT_DIR = PROJECT_ROOT / "reports" / "daily-signal-pipeline"

DEFAULT_CONFIG: dict[str, Any] = {
    "market": "TH",
    "db_path": str(signal_ledger.DEFAULT_DB_PATH),
    "theses_dir": str(signal_ledger.DEFAULT_THESES_DIR),
    "signal_files": {
        "enabled": True,
        "patterns": [
            "state/signals/*.json",
            "state/signals/*.yaml",
            "reports/vcp_screener_*.json",
            "reports/canslim_screener_*.json",
            "reports/thai_swing_*.json",
        ],
        "max_files_per_pattern": 3,
    },
    "output_dir": str(DEFAULT_REPORT_DIR),
    "horizons": [5, 20, 60],
    "analysis": {
        "enabled": False,
        "url": "http://127.0.0.1:5050/api/run",
        "timeout_seconds": 900,
    },
    "auto_paper": {
        "enabled": True,
        "execute": False,
        "kill_switch": False,
        "require_dual_check": True,
        "require_regime_gate": True,
        "regime_recommendation": None,
        "hold_style": "overnight",
        "dual_check_bars": True,
        "min_score": 70.0,
        "max_age_days": 10,
        "max_new_positions": 2,
        "max_open_positions": 5,
        "high_score_override_min": 85.0,
        "max_open_positions_with_override": 8,
        "shares": 100,
        "derive_missing_risk": True,
        "default_stop_pct": 8.0,
        "target_r": 2.0,
        "dynamic_decision": True,
        "min_confirmation_score": 0.6,
        "min_expected_net_r": 0.05,
        "cooldown_after_loss_days": 2,
        "preserve_signal_plan": True,
        "fingerprint_block": True,
        "fingerprint_min_closed": 2,
        "fingerprint_min_win_rate": 0.4,
        "fingerprint_max_avg_realized_r": -0.25,
        "fee_model": {
            "broker": "innovestx",
            "commission_pct": 0.15,
            "trading_fee_pct": 0.005,
            "clearing_fee_pct": 0.001,
            "vat_pct": 7.0,
            "slippage_bps": 5.0,
        },
        "account_size": 100_000.0,
        "risk_per_trade_pct": 0.5,
        "max_position_pct": 10.0,
        "max_portfolio_heat_pct": 2.0,
        "board_lot_size": 100,
        "market_overrides": {
            "TH": {
                "board_lot_size": 100,
                "shares": 100,
                "fee_model": {
                    "broker": "innovestx",
                    "commission_pct": 0.15,
                    "trading_fee_pct": 0.005,
                    "clearing_fee_pct": 0.001,
                    "vat_pct": 7.0,
                    "slippage_bps": 5.0,
                },
            },
            "US": {
                "account_size": 1_000.0,
                "board_lot_size": 1,
                "shares": 1,
                "max_position_pct": 25.0,
                "risk_per_trade_pct": 1.0,
                "stop_pct_min": 5.0,
                "stop_pct_cap": 7.5,
                "fee_model": {
                    "broker": "us_zero_comm",
                    "commission_pct": 0.0,
                    "trading_fee_pct": 0.0,
                    "clearing_fee_pct": 0.0,
                    "vat_pct": 0.0,
                    "slippage_bps": 5.0,
                },
            },
        },
        "regime_policy": {
            "NEW_ENTRY_ALLOWED": {"allow_open": True, "risk_scale": 1.0},
            "REDUCE_ONLY": {"allow_open": True, "risk_scale": 0.5},
            "CASH_PRIORITY": {"allow_open": False, "risk_scale": 0.0},
        },
        "source_rules": {
            "thai-swing-dip": {
                "min_score": 72,
                "max_new_per_run": 2,
                "max_open": 3,
                "target_r": 1.5,
                "stop_pct_cap": 4.5,
                "take_profit_r": 1.5,
                "max_hold_days": 15,
                "time_stop_min_r": -0.3,
                "velocity_stall_days": 8,
                "trail_after_r": 1.0,
                "trail_stop_r": 0.0,
            },
            "thai-swing-momentum": {
                "min_score": 85,
                "max_new_per_run": 1,
                "max_open": 2,
                "target_r": 1.3,
                "stop_pct_cap": 4.5,
                "take_profit_r": 1.3,
                "max_hold_days": 15,
                "time_stop_min_r": -0.2,
                "velocity_stall_days": 8,
                "trail_after_r": 1.0,
                "trail_stop_r": 0.0,
            },
            "vcp-screener": {
                "min_score": 75,
                "max_new_per_run": 2,
                "max_open": 4,
                "target_r": 2.5,
                "stop_pct_cap": 7.0,
                "take_profit_r": 2.5,
                "max_hold_days": 15,
                "time_stop_min_r": -0.5,
                "velocity_stall_days": 8,
                "trail_after_r": 1.5,
                "trail_stop_r": 0.5,
            },
            "canslim-screener": {
                "min_score": 75,
                "max_new_per_run": 2,
                "max_open": 4,
                "target_r": 2.5,
                "stop_pct_cap": 7.0,
                "take_profit_r": 2.5,
                "max_hold_days": 15,
                "time_stop_min_r": -0.5,
                "velocity_stall_days": 8,
                "trail_after_r": 1.5,
                "trail_stop_r": 0.5,
            },
        },
    },
    "paper_exit_rules": {
        "thai-swing-dip": {
            "take_profit_r": 1.5,
            "max_hold_days": 15,
            "time_stop_min_r": -0.3,
            "velocity_stall_days": 8,
            "trail_after_r": 1.0,
            "trail_stop_r": 0.0,
        },
        "thai-swing-momentum": {
            "take_profit_r": 1.3,
            "max_hold_days": 15,
            "time_stop_min_r": -0.2,
            "velocity_stall_days": 8,
            "trail_after_r": 1.0,
            "trail_stop_r": 0.0,
        },
        "vcp-screener": {
            "take_profit_r": 2.5,
            "max_hold_days": 15,
            "time_stop_min_r": -0.5,
            "velocity_stall_days": 8,
            "trail_after_r": 1.5,
            "trail_stop_r": 0.5,
        },
        "canslim-screener": {
            "take_profit_r": 2.5,
            "max_hold_days": 15,
            "time_stop_min_r": -0.5,
            "velocity_stall_days": 8,
            "trail_after_r": 1.5,
            "trail_stop_r": 0.5,
        },
    },
    "exposure": {
        "reports_dir": "reports",
        "enabled": True,
    },
    "expectancy_calibration": {
        "enabled": True,
        "apply": False,
        "min_closed": 20,
    },
}


def _deep_merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(path: str | Path | None = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    config = deepcopy(DEFAULT_CONFIG)
    if path:
        config_path = Path(path)
        if config_path.exists():
            loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
            if not isinstance(loaded, dict):
                raise ValueError(f"config must be a mapping: {config_path}")
            config = _deep_merge(config, loaded)
    return config


def _as_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _fetch_analysis(config: dict[str, Any]) -> dict[str, Any]:
    analysis = config.get("analysis") or {}
    if not analysis.get("enabled"):
        return {"enabled": False, "ok": True, "status": "skipped"}

    url = str(analysis.get("url") or DEFAULT_CONFIG["analysis"]["url"])
    timeout = int(analysis.get("timeout_seconds") or 900)
    params = urllib.parse.urlencode({"market": config["market"]})
    separator = "&" if "?" in url else "?"
    request_url = f"{url}{separator}{params}"
    with urllib.request.urlopen(request_url, timeout=timeout) as response:
        body = response.read().decode("utf-8")
    payload = json.loads(body) if body else {}
    return {
        "enabled": True,
        "ok": str(payload.get("status", "")).lower() != "failed",
        "status": payload.get("status", "unknown"),
        "run_at": payload.get("run_at"),
    }


def _resolve_signal_files(config: dict[str, Any]) -> list[Path]:
    cfg = config.get("signal_files") or {}
    if not cfg.get("enabled", True):
        return []
    max_files = int(cfg.get("max_files_per_pattern") or 3)
    paths: list[Path] = []
    for pattern in cfg.get("patterns") or []:
        matches = sorted(
            _as_path(pattern).parent.glob(_as_path(pattern).name),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        paths.extend(matches[:max_files])
    return sorted(set(paths))


def resolve_market_auto_paper_config(
    config: dict[str, Any], market: str | None = None
) -> dict[str, Any]:
    """Return auto_paper settings with market-specific overrides (TH vs US) applied."""
    paper = deepcopy(config.get("auto_paper") or {})
    overrides_map = paper.pop("market_overrides", None)
    resolved_market = str(market or config.get("market") or "").strip().upper()
    if isinstance(overrides_map, dict) and resolved_market in overrides_map:
        override = overrides_map[resolved_market]
        if isinstance(override, dict):
            # Replace fee_model cleanly when broker changes instead of blending TH+US fees.
            if "fee_model" in override and isinstance(override["fee_model"], dict):
                paper["fee_model"] = deepcopy(override["fee_model"])
                override = {k: v for k, v in override.items() if k != "fee_model"}
            paper = _deep_merge(paper, override)
    elif resolved_market == "US":
        # Safe fallback if state/automation_config.yaml predates market_overrides.
        paper["board_lot_size"] = 1
        paper["shares"] = 1
        if (paper.get("fee_model") or {}).get("broker") == "innovestx":
            paper["fee_model"] = {
                "broker": "us_zero_comm",
                "commission_pct": 0.0,
                "trading_fee_pct": 0.0,
                "clearing_fee_pct": 0.0,
                "vat_pct": 0.0,
                "slippage_bps": 5.0,
            }
    return paper


def _build_auto_config(
    config: dict[str, Any], as_of: date | None = None
) -> auto_paper.AutoPaperConfig:
    paper = resolve_market_auto_paper_config(config, config.get("market"))
    execution_mode = resolve_execution_mode(paper)
    dry_run = execution_mode != "paper"
    fee_model = paper.get("fee_model") or {}
    transaction_cost_bps = (
        effective_transaction_cost_bps(fee_model)
        if fee_model
        else float(paper.get("transaction_cost_bps", 0.0))
    )
    exposure_cfg = config.get("exposure") or {}
    regime_recommendation = paper.get("regime_recommendation")
    if regime_recommendation is None and exposure_cfg.get("enabled", True):
        reports_dir = _as_path(exposure_cfg.get("reports_dir") or "reports")
        regime_recommendation = auto_paper_gates.load_regime_recommendation(
            reports_dir, config.get("market")
        )
    return auto_paper.AutoPaperConfig(
        market=config.get("market"),
        min_score=float(paper.get("min_score", 70.0)),
        max_age_days=int(paper.get("max_age_days", 10)),
        max_new_positions=int(paper.get("max_new_positions", 3)),
        max_open_positions=(
            int(paper["max_open_positions"])
            if paper.get("max_open_positions") is not None
            else None
        ),
        high_score_override_min=(
            float(paper["high_score_override_min"])
            if paper.get("high_score_override_min") is not None
            else None
        ),
        max_open_positions_with_override=(
            int(paper["max_open_positions_with_override"])
            if paper.get("max_open_positions_with_override") is not None
            else None
        ),
        shares=int(paper.get("shares", 100)),
        derive_missing_risk=bool(paper.get("derive_missing_risk", True)),
        default_stop_pct=float(paper.get("default_stop_pct", 8.0)),
        target_r=float(paper.get("target_r", 2.0)),
        transaction_cost_bps=transaction_cost_bps,
        fee_model=fee_model,
        account_size=float(paper["account_size"]) if paper.get("account_size") else None,
        risk_per_trade_pct=(
            float(paper["risk_per_trade_pct"]) if paper.get("risk_per_trade_pct") else None
        ),
        max_position_pct=float(paper["max_position_pct"])
        if paper.get("max_position_pct")
        else None,
        max_portfolio_heat_pct=(
            float(paper["max_portfolio_heat_pct"]) if paper.get("max_portfolio_heat_pct") else None
        ),
        board_lot_size=int(paper.get("board_lot_size", 100)),
        dynamic_decision=bool(paper.get("dynamic_decision", False)),
        min_confirmation_score=float(paper.get("min_confirmation_score", 0.6)),
        min_expected_net_r=float(paper.get("min_expected_net_r", 0.0)),
        cooldown_after_loss_days=int(paper.get("cooldown_after_loss_days", 2)),
        preserve_signal_plan=bool(paper.get("preserve_signal_plan", False)),
        source_rules=paper.get("source_rules") or {},
        as_of=as_of,
        dry_run=dry_run,
        execution_mode=execution_mode,
        enabled=bool(paper.get("enabled", True)),
        kill_switch=bool(paper.get("kill_switch", False)),
        require_dual_check=bool(paper.get("require_dual_check", False)),
        require_regime_gate=bool(paper.get("require_regime_gate", False)),
        regime_recommendation=str(regime_recommendation) if regime_recommendation else None,
        regime_policy=paper.get("regime_policy") or {},
        hold_style=str(paper.get("hold_style") or "overnight"),
        require_verified_earnings=(
            bool(paper["require_verified_earnings"])
            if paper.get("require_verified_earnings") is not None
            else None
        ),
        dual_check_bars=bool(paper.get("dual_check_bars", True)),
        fingerprint_block=bool(paper.get("fingerprint_block", True)),
        fingerprint_min_closed=int(paper.get("fingerprint_min_closed", 2)),
        fingerprint_min_win_rate=float(paper.get("fingerprint_min_win_rate", 0.4)),
        fingerprint_max_avg_realized_r=float(paper.get("fingerprint_max_avg_realized_r", -0.25)),
        use_dynamic_atr=bool(paper.get("use_dynamic_atr", False)),
        atr_multiplier=float(
            paper.get("atr_multiplier") if paper.get("atr_multiplier") is not None else 1.2
        ),
        stop_pct_min=(
            float(paper["stop_pct_min"]) if paper.get("stop_pct_min") is not None else None
        ),
        stop_pct_cap=(
            float(paper["stop_pct_cap"]) if paper.get("stop_pct_cap") is not None else None
        ),
        use_sector_filter=bool(paper.get("use_sector_filter", False)),
        min_sector_relative_return=float(
            paper.get("min_sector_relative_return")
            if paper.get("min_sector_relative_return") is not None
            else -2.0
        ),
        enrich_features_from_bars=bool(paper.get("enrich_features_from_bars", True)),
        require_confirmation_features=bool(paper.get("require_confirmation_features", False)),
        use_intelligence_filter=bool(paper.get("use_intelligence_filter", False)),
        intelligence_allow_network=bool(paper.get("intelligence_allow_network", False)),
        use_nvdr_filter=bool(paper.get("use_nvdr_filter", False)),
        use_calibrated_prior=bool(paper.get("use_calibrated_prior", False)),
        calibration_min_samples=int(paper.get("calibration_min_samples", 10)),
    )


def _report_paths(output_dir: Path, run_date: date) -> tuple[Path, Path]:
    stem = f"daily_signal_pipeline_{run_date.isoformat()}"
    return output_dir / f"{stem}.json", output_dir / f"{stem}.md"


def write_reports(result: dict[str, Any], output_dir: str | Path) -> dict[str, str]:
    out_dir = _as_path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_date = date.fromisoformat(result["run_date"])
    json_path, md_path = _report_paths(out_dir, run_date)
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Daily Signal Pipeline",
        "",
        f"- Run date: {result['run_date']}",
        f"- Market: {result['market']}",
        f"- Execution mode: {result.get('execution_mode', 'dry_run')}",
        f"- Analysis: {result['analysis']['status']}",
        f"- Ingested theses: {result['ingest']['theses']['inserted']} inserted, {result['ingest']['theses']['updated']} updated, {result['ingest']['theses']['skipped']} skipped",
        f"- Ingested signal files: {result['ingest']['signals']['files']} files, {result['ingest']['signals']['inserted']} inserted, {result['ingest']['signals']['updated']} updated",
        f"- Outcomes updated: {result['outcomes']['outcomes_updated']} rows, {result['outcomes']['complete_outcomes']} complete",
        f"- Auto-paper: {result['auto_paper']['eligible']} eligible, {result['auto_paper']['opened']} opened, dry_run={result['auto_paper']['dry_run']}",
        f"- Kill switch: {result['auto_paper'].get('kill_switch', False)}",
        f"- Regime: {(result['auto_paper'].get('regime') or {}).get('recommendation') or 'n/a'}",
        f"- Ledger signals: {result['signals']['total']}",
        f"- Completed signals: {result['signals']['completed_signals']}",
        "",
        "## Notes",
        "",
        "- Auto-paper opens simulated positions only.",
        "- Dual-Check + regime gates apply when enabled in automation_config.",
        "- Real-money execution is intentionally outside this pipeline.",
    ]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}


def run_pipeline(
    config: dict[str, Any],
    *,
    analysis_runner: Callable[[dict[str, Any]], dict[str, Any]] = _fetch_analysis,
    open_fn: Callable[..., dict[str, Any]] | None = None,
    as_of: date | None = None,
    write_output: bool = True,
) -> dict[str, Any]:
    market = str(config.get("market") or "TH").upper()
    config = _deep_merge(config, {"market": market})
    run_date = as_of or date.today()
    db_path = _as_path(config.get("db_path", signal_ledger.DEFAULT_DB_PATH))
    job_store = JobRunStore(db_path)
    execution_mode = resolve_execution_mode(config.get("auto_paper") or {})
    run_id = job_store.start(
        "daily_signal_pipeline",
        market=market,
        metadata={"execution_mode": execution_mode, "run_date": run_date.isoformat()},
    )

    try:
        try:
            analysis_result = analysis_runner(config)
        except Exception as exc:
            analysis_result = {"enabled": True, "ok": False, "status": "failed", "error": str(exc)}

        horizons = tuple(int(x) for x in config.get("horizons", DEFAULT_CONFIG["horizons"]))
        theses_dir = _as_path(config.get("theses_dir", signal_ledger.DEFAULT_THESES_DIR))

        with signal_ledger.connect(db_path) as conn:
            thesis_ingest = signal_ledger.ingest_theses(conn, theses_dir, derive_missing_risk=True)
            signal_ingest = signal_ledger.ingest_signal_files(
                conn, _resolve_signal_files(config), derive_missing_risk=True
            )
            ingest_result = {"theses": thesis_ingest, "signals": signal_ingest}
            outcome_result = signal_ledger.update_outcomes(conn, horizons=horizons, market=market)

            cal_cfg = config.get("expectancy_calibration") or {}
            calibration_result: dict[str, Any] = {"enabled": False}
            if cal_cfg.get("enabled", True):
                paper_cfg = config.get("auto_paper") or {}
                calibration_result = expectancy_calibrator.run_calibration(
                    conn,
                    market=market,
                    source_rules=paper_cfg.get("source_rules") or {},
                    default_min_score=float(paper_cfg.get("min_score", 70.0)),
                    min_closed=int(cal_cfg.get("min_closed", 20)),
                    apply=bool(cal_cfg.get("apply", False)),
                )
                if calibration_result.get("applied_source_rules") is not None:
                    config.setdefault("auto_paper", {})["source_rules"] = calibration_result[
                        "applied_source_rules"
                    ]
                out_dir = _as_path(config.get("output_dir", DEFAULT_REPORT_DIR))
                cal_path = out_dir / f"expectancy_calibration_{run_date.isoformat()}.json"
                expectancy_calibrator.write_calibration_report(calibration_result, cal_path)
                calibration_result["report"] = str(cal_path)

            auto_config = _build_auto_config(config, as_of=run_date)
            if open_fn is None:
                auto_result = auto_paper.run_auto_paper(conn, auto_config)
            else:
                auto_result = auto_paper.run_auto_paper(conn, auto_config, open_fn=open_fn)
            signal_counts = signal_ledger.get_signal_counts(conn, market=market)
            outcome_summary = signal_ledger.outcome_summary(conn, market=market)

        result = {
            "run_id": run_id,
            "run_at": isoformat_seconds(),
            "run_date": run_date.isoformat(),
            "market": market,
            "execution_mode": execution_mode,
            "analysis": analysis_result,
            "ingest": ingest_result,
            "outcomes": outcome_result,
            "expectancy_calibration": calibration_result,
            "auto_paper": auto_result,
            "signals": signal_counts,
            "outcome_summary": outcome_summary,
        }
        if write_output:
            result["reports"] = write_reports(result, config.get("output_dir", DEFAULT_REPORT_DIR))
        job_store.finish(
            run_id,
            metadata={
                "execution_mode": execution_mode,
                "opened": auto_result.get("opened", 0),
                "eligible": auto_result.get("eligible", 0),
            },
        )
        return result
    except Exception as exc:
        job_store.fail(run_id, str(exc))
        raise


def run_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run daily signal maintenance pipeline")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    parser.add_argument("--market", choices=["US", "TH"])
    parser.add_argument("--db-path")
    parser.add_argument("--theses-dir")
    parser.add_argument("--output-dir")
    parser.add_argument("--as-of")
    parser.add_argument("--run-analysis", action="store_true")
    parser.add_argument("--no-run-analysis", action="store_true")
    parser.add_argument("--execute-auto-paper", action="store_true")
    parser.add_argument("--no-auto-paper", action="store_true")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    if args.market:
        config["market"] = args.market
    if args.db_path:
        config["db_path"] = args.db_path
    if args.theses_dir:
        config["theses_dir"] = args.theses_dir
    if args.output_dir:
        config["output_dir"] = args.output_dir
    if args.run_analysis:
        config.setdefault("analysis", {})["enabled"] = True
    if args.no_run_analysis:
        config.setdefault("analysis", {})["enabled"] = False
    if args.execute_auto_paper:
        config.setdefault("auto_paper", {})["enabled"] = True
        config.setdefault("auto_paper", {})["execute"] = True
        config.setdefault("auto_paper", {})["execution_mode"] = "paper"
    if args.no_auto_paper:
        config.setdefault("auto_paper", {})["enabled"] = False
        config.setdefault("auto_paper", {})["execute"] = False
        config.setdefault("auto_paper", {})["execution_mode"] = "dry_run"

    as_of = date.fromisoformat(args.as_of) if args.as_of else None
    result = run_pipeline(config, as_of=as_of)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["analysis"].get("ok", False) else 2


if __name__ == "__main__":
    raise SystemExit(run_cli())
