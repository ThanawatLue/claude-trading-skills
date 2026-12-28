"""Smoke tests for the technical-analyst skill metadata."""

from __future__ import annotations

from pathlib import Path

import yaml


def test_technical_analyst_skill_frontmatter() -> None:
    skill_md = Path(__file__).resolve().parents[1] / "SKILL.md"
    assert skill_md.is_file()
    content = skill_md.read_text(encoding="utf-8")
    assert content.startswith("---")
    parts = content.split("---", 2)
    assert len(parts) == 3
    meta = yaml.safe_load(parts[1]) or {}
    assert meta.get("name") == "technical-analyst"
    assert isinstance(meta.get("description"), str) and meta["description"].strip()
