#!/usr/bin/env python3
"""Merge template automation defaults into state/automation_config.yaml.

Preserves operator overrides (execute, account_size, fee_model, etc.) while
adding new keys such as fingerprint_block and updated source/exit rules.

Hardening keys under FORCE_TEMPLATE_PATHS always refresh from the template so
VM state cannot keep stale exit/fingerprint settings after deploy.
"""

from __future__ import annotations

import argparse
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = PROJECT_ROOT / "config" / "automation_config.template.yaml"
DEFAULT_STATE = PROJECT_ROOT / "state" / "automation_config.yaml"

# Dot-paths refreshed from template on every sync (state cannot pin stale values).
FORCE_TEMPLATE_PATHS = (
    "paper_exit_rules",
    "auto_paper.market_overrides",
    "auto_paper.fingerprint_block",
    "auto_paper.fingerprint_min_closed",
    "auto_paper.fingerprint_min_win_rate",
    "auto_paper.fingerprint_max_avg_realized_r",
    "auto_paper.min_expected_net_r",
    "auto_paper.require_dual_check",
    "auto_paper.require_regime_gate",
    "auto_paper.preserve_signal_plan",
    "auto_paper.use_dynamic_atr",
    "auto_paper.atr_multiplier",
    "auto_paper.stop_pct_min",
    "auto_paper.stop_pct_cap",
    "auto_paper.enrich_features_from_bars",
    "auto_paper.require_confirmation_features",
    "auto_paper.use_sector_filter",
    "auto_paper.min_sector_relative_return",
    "auto_paper.use_intelligence_filter",
    "auto_paper.intelligence_allow_network",
    "auto_paper.use_nvdr_filter",
    "auto_paper.use_calibrated_prior",
    "auto_paper.calibration_min_samples",
    "auto_paper.use_scale_out",
    "auto_paper.scale_out_r",
    "auto_paper.scale_out_fraction",
    "auto_paper.early_fakeout_enabled",
    "auto_paper.early_fakeout_vol_ratio",
    "auto_paper.early_fakeout_max_mfe_r",
    "auto_paper.source_rules.thai-swing-dip.min_score",
    "auto_paper.source_rules.thai-swing-dip.max_new_per_run",
    "auto_paper.source_rules.thai-swing-dip.max_open",
    "auto_paper.source_rules.thai-swing-dip.max_hold_days",
    "auto_paper.source_rules.thai-swing-dip.time_stop_min_r",
    "auto_paper.source_rules.thai-swing-dip.target_r",
    "auto_paper.source_rules.thai-swing-dip.take_profit_r",
    "auto_paper.source_rules.thai-swing-dip.stop_pct_min",
    "auto_paper.source_rules.thai-swing-dip.stop_pct_cap",
    "auto_paper.source_rules.thai-swing-dip.use_dynamic_atr",
    "auto_paper.source_rules.thai-swing-dip.atr_multiplier",
    "auto_paper.source_rules.thai-swing-dip.early_fakeout_enabled",
    "auto_paper.source_rules.thai-swing-dip.early_fakeout_vol_ratio",
    "auto_paper.source_rules.thai-swing-dip.early_fakeout_max_mfe_r",
    "auto_paper.source_rules.thai-swing-dip.velocity_stall_days",
    "auto_paper.source_rules.thai-swing-dip.velocity_min_mfe_r",
    "auto_paper.source_rules.thai-swing-momentum.min_score",
    "auto_paper.source_rules.thai-swing-momentum.max_new_per_run",
    "auto_paper.source_rules.thai-swing-momentum.max_open",
    "auto_paper.source_rules.thai-swing-momentum.max_hold_days",
    "auto_paper.source_rules.thai-swing-momentum.time_stop_min_r",
    "auto_paper.source_rules.thai-swing-momentum.target_r",
    "auto_paper.source_rules.thai-swing-momentum.take_profit_r",
    "auto_paper.source_rules.thai-swing-momentum.stop_pct_min",
    "auto_paper.source_rules.thai-swing-momentum.stop_pct_cap",
    "auto_paper.source_rules.thai-swing-momentum.use_dynamic_atr",
    "auto_paper.source_rules.thai-swing-momentum.atr_multiplier",
    "auto_paper.source_rules.thai-swing-momentum.early_fakeout_enabled",
    "auto_paper.source_rules.thai-swing-momentum.early_fakeout_vol_ratio",
    "auto_paper.source_rules.thai-swing-momentum.early_fakeout_max_mfe_r",
    "auto_paper.source_rules.thai-swing-momentum.velocity_stall_days",
    "auto_paper.source_rules.thai-swing-momentum.velocity_min_mfe_r",
    "auto_paper.source_rules.vcp-screener.target_r",
    "auto_paper.source_rules.vcp-screener.take_profit_r",
    "auto_paper.source_rules.vcp-screener.max_hold_days",
    "auto_paper.source_rules.vcp-screener.time_stop_min_r",
    "auto_paper.source_rules.vcp-screener.stop_pct_min",
    "auto_paper.source_rules.vcp-screener.stop_pct_cap",
    "auto_paper.source_rules.vcp-screener.use_dynamic_atr",
    "auto_paper.source_rules.vcp-screener.atr_multiplier",
    "auto_paper.source_rules.vcp-screener.early_fakeout_enabled",
    "auto_paper.source_rules.vcp-screener.early_fakeout_vol_ratio",
    "auto_paper.source_rules.vcp-screener.early_fakeout_max_mfe_r",
    "auto_paper.source_rules.vcp-screener.velocity_stall_days",
    "auto_paper.source_rules.vcp-screener.velocity_min_mfe_r",
    "auto_paper.source_rules.vcp-screener.use_scale_out",
    "auto_paper.source_rules.vcp-screener.scale_out_r",
    "auto_paper.source_rules.vcp-screener.scale_out_fraction",
    "auto_paper.source_rules.vcp-screener.ratchet_tiers",
    "auto_paper.source_rules.vcp-screener.profit_lock_days",
    "auto_paper.source_rules.vcp-screener.profit_lock_min_r",
    "auto_paper.source_rules.vcp-screener.profit_lock_stop_r",
    "auto_paper.source_rules.vcp-screener.market_overrides",
    "auto_paper.source_rules.canslim-screener.target_r",
    "auto_paper.source_rules.canslim-screener.take_profit_r",
    "auto_paper.source_rules.canslim-screener.max_hold_days",
    "auto_paper.source_rules.canslim-screener.time_stop_min_r",
    "auto_paper.source_rules.canslim-screener.stop_pct_min",
    "auto_paper.source_rules.canslim-screener.stop_pct_cap",
    "auto_paper.source_rules.canslim-screener.use_dynamic_atr",
    "auto_paper.source_rules.canslim-screener.atr_multiplier",
    "auto_paper.source_rules.canslim-screener.early_fakeout_enabled",
    "auto_paper.source_rules.canslim-screener.early_fakeout_vol_ratio",
    "auto_paper.source_rules.canslim-screener.early_fakeout_max_mfe_r",
    "auto_paper.source_rules.canslim-screener.velocity_stall_days",
    "auto_paper.source_rules.canslim-screener.velocity_min_mfe_r",
    "auto_paper.source_rules.canslim-screener.use_scale_out",
    "auto_paper.source_rules.canslim-screener.scale_out_r",
    "auto_paper.source_rules.canslim-screener.scale_out_fraction",
    "auto_paper.source_rules.canslim-screener.ratchet_tiers",
    "auto_paper.source_rules.jules_ai.stop_pct_min",
    "auto_paper.source_rules.jules_ai.stop_pct_cap",
    "auto_paper.source_rules.jules_ai.scale_out_r",
    "auto_paper.source_rules.jules_ai.scale_out_fraction",
    "auto_paper.source_rules.jules_ai.max_hold_days",
    "auto_paper.source_rules.jules_ai.profit_lock_days",
    "auto_paper.source_rules.jules_ai.profit_lock_min_r",
    "auto_paper.source_rules.jules_ai.profit_lock_stop_r",
    "auto_paper.source_rules.jules_ai.ratchet_tiers",
    "auto_paper.source_rules.jules_ai.market_overrides",
)

PURGE_STATE_PATHS = (
    "auto_paper.source_rules.thai-swing-dip.trail_after_r",
    "auto_paper.source_rules.thai-swing-dip.trail_stop_r",
    "auto_paper.source_rules.thai-swing-dip.ratchet_tiers",
    "auto_paper.source_rules.thai-swing-momentum.trail_after_r",
    "auto_paper.source_rules.thai-swing-momentum.trail_stop_r",
    "auto_paper.source_rules.thai-swing-momentum.ratchet_tiers",
    "auto_paper.source_rules.vcp-screener.trail_after_r",
    "auto_paper.source_rules.vcp-screener.trail_stop_r",
)


def _deep_merge(base: dict, overrides: dict) -> dict:
    merged = deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _get_path(data: dict[str, Any], path: str) -> Any:
    cur: Any = data
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _set_path(data: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    cur = data
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = deepcopy(value)


def _delete_path(data: dict[str, Any], path: str) -> None:
    parts = path.split(".")
    cur = data
    for part in parts[:-1]:
        if not isinstance(cur, dict) or part not in cur:
            return
        cur = cur[part]
    if isinstance(cur, dict):
        cur.pop(parts[-1], None)


def _apply_forced_template_paths(
    merged: dict[str, Any], template: dict[str, Any]
) -> dict[str, Any]:
    out = deepcopy(merged)
    for path in PURGE_STATE_PATHS:
        _delete_path(out, path)
    for path in FORCE_TEMPLATE_PATHS:
        value = _get_path(template, path)
        if value is None:
            continue
        _set_path(out, path, value)
    return out


def sync_config(template_path: Path, state_path: Path, *, write: bool = True) -> dict:
    template = yaml.safe_load(template_path.read_text(encoding="utf-8")) or {}
    if not isinstance(template, dict):
        raise ValueError(f"template must be a mapping: {template_path}")

    if state_path.exists():
        current = yaml.safe_load(state_path.read_text(encoding="utf-8")) or {}
        if not isinstance(current, dict):
            raise ValueError(f"state config must be a mapping: {state_path}")
        # Template provides defaults; existing state wins on conflicts,
        # then forced paths refresh from template.
        merged = _apply_forced_template_paths(_deep_merge(template, current), template)
    else:
        merged = deepcopy(template)

    if write:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            yaml.safe_dump(merged, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
    return merged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if not args.template.exists():
        print(f"ERROR: template not found: {args.template}", file=sys.stderr)
        return 1

    merged = sync_config(args.template, args.state, write=not args.dry_run)
    action = "would write" if args.dry_run else "wrote"
    dip = ((merged.get("auto_paper") or {}).get("source_rules") or {}).get("thai-swing-dip") or {}
    print(
        f"{action} {args.state} "
        f"(dip max_hold_days={dip.get('max_hold_days')} "
        f"time_stop_min_r={dip.get('time_stop_min_r')} "
        f"min_score={dip.get('min_score')})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
