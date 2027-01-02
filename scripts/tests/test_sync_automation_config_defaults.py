from __future__ import annotations

from pathlib import Path

import yaml

from scripts.sync_automation_config_defaults import sync_config


def test_sync_preserves_state_overrides(tmp_path: Path) -> None:
    template = tmp_path / "template.yaml"
    state = tmp_path / "state.yaml"
    template.write_text(
        """
auto_paper:
  execute: false
  fingerprint_block: true
  min_expected_net_r: 0.05
  require_dual_check: true
  source_rules:
    thai-swing-dip:
      min_score: 85
      max_new_per_run: 1
      max_hold_days: 4
      time_stop_min_r: -0.3
paper_exit_rules:
  thai-swing-dip:
    max_hold_days: 4
    time_stop_min_r: -0.3
""".strip(),
        encoding="utf-8",
    )
    state.write_text(
        """
auto_paper:
  execute: true
  account_size: 30000
  fingerprint_block: false
  min_expected_net_r: 0.0
  source_rules:
    thai-swing-dip:
      target_r: 1.0
      max_hold_days: 2
      time_stop_min_r: 0.2
paper_exit_rules:
  thai-swing-dip:
    max_hold_days: 2
""".strip(),
        encoding="utf-8",
    )

    merged = sync_config(template, state, write=True)

    assert merged["auto_paper"]["execute"] is True
    assert merged["auto_paper"]["account_size"] == 30000
    assert merged["auto_paper"]["fingerprint_block"] is True
    assert merged["auto_paper"]["min_expected_net_r"] == 0.05
    assert merged["auto_paper"]["source_rules"]["thai-swing-dip"]["min_score"] == 85
    assert merged["auto_paper"]["source_rules"]["thai-swing-dip"]["target_r"] == 1.0
    assert merged["auto_paper"]["source_rules"]["thai-swing-dip"]["max_hold_days"] == 4
    assert merged["auto_paper"]["source_rules"]["thai-swing-dip"]["time_stop_min_r"] == -0.3
    assert merged["paper_exit_rules"]["thai-swing-dip"]["max_hold_days"] == 4
    saved = yaml.safe_load(state.read_text(encoding="utf-8"))
    assert saved["auto_paper"]["execute"] is True


def test_template_source_and_exit_rules_are_aligned() -> None:
    template_path = (
        Path(__file__).resolve().parents[2] / "config" / "automation_config.template.yaml"
    )
    template = yaml.safe_load(template_path.read_text(encoding="utf-8"))
    source_rules = template["auto_paper"]["source_rules"]
    exit_rules = template["paper_exit_rules"]

    for source, exit_cfg in exit_rules.items():
        assert source in source_rules, f"{source} missing from auto_paper.source_rules"
        src_cfg = source_rules[source]
        for key in (
            "take_profit_r",
            "max_hold_days",
            "time_stop_min_r",
            "velocity_stall_days",
            "velocity_min_mfe_r",
        ):
            assert src_cfg[key] == exit_cfg[key], f"{source}.{key} mismatch"


def test_sync_propagates_market_overrides_and_accuracy_flags(tmp_path: Path) -> None:
    template_path = (
        Path(__file__).resolve().parents[2] / "config" / "automation_config.template.yaml"
    )
    state = tmp_path / "state.yaml"
    state.write_text(
        yaml.safe_dump(
            {
                "market": "TH",
                "auto_paper": {
                    "execute": True,
                    "account_size": 30000,
                    "use_sector_filter": False,
                },
            }
        ),
        encoding="utf-8",
    )

    merged = sync_config(template_path, state, write=True)
    paper = merged["auto_paper"]

    assert paper["execute"] is True
    assert paper["account_size"] == 30000
    assert "market_overrides" in paper
    assert paper["enrich_features_from_bars"] is True
    assert paper["require_confirmation_features"] is True
    assert paper["use_sector_filter"] is True
    assert paper["use_intelligence_filter"] is True
    assert paper["intelligence_allow_network"] is True
    assert paper["use_nvdr_filter"] is True
    assert paper["use_calibrated_prior"] is True
    assert paper["calibration_min_samples"] == 10
    jules = paper["source_rules"]["jules_ai"]
    assert jules["scale_out_r"] == 1.0
    assert jules["scale_out_fraction"] == 0.5
    assert jules["max_hold_days"] == 12
    assert jules["profit_lock_days"] == 5
    assert jules["market_overrides"]["US"]["max_hold_days"] == 10
    assert paper["source_rules"]["vcp-screener"]["ratchet_tiers"] == [[2.0, 1.0]]
    assert paper["source_rules"]["canslim-screener"]["ratchet_tiers"] == [[2.0, 1.0]]
    assert paper["source_rules"]["thai-swing-dip"]["stop_pct_min"] >= 4.5
    assert paper["source_rules"]["vcp-screener"]["stop_pct_min"] == 5.5
    assert paper["source_rules"]["canslim-screener"]["stop_pct_min"] == 5.5
