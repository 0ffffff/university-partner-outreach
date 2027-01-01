#!/usr/bin/env python3
"""Wrapper: run the validator that ships with the per-company skill."""

import runpy
from pathlib import Path

TARGET = (
    Path(__file__).resolve().parents[1]
    / "skills/university-partner-outreach/scripts/validate_outreach_csv.py"
)

if __name__ == "__main__":
    runpy.run_path(str(TARGET), run_name="__main__")
