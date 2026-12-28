#!/usr/bin/env python3
"""Thin wrapper delegating to the canonical update_db script in .agents/skills/update_db/."""
import runpy
from pathlib import Path

_CANONICAL = (
    Path(__file__).resolve().parents[3]
    / ".agents"
    / "skills"
    / "update_db"
    / "check_and_update_db.py"
)

if __name__ == "__main__":
    runpy.run_path(str(_CANONICAL), run_name="__main__")
