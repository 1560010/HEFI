#!/usr/bin/env python3
"""Convenience wrapper: python scripts/smoke_download.py"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hefi.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["smoke", *sys.argv[1:]]))
