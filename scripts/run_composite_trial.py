#!/usr/bin/env python3
"""Run experimental equal-weight HEFI composite trial (not official ranking)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hefi.compute.composite_pipeline import run_composite_trial
from hefi.config import load_settings


def main() -> int:
    settings = load_settings()
    summary = run_composite_trial(settings)
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
