"""Resolve runtime and bundled resource locations."""

import os
import sys
from pathlib import Path


def runtime_root():
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    root = base / "LANShare"
    for name in ("data", "logs", "partial_transfers", "identity"):
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


def resource(name):
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / name
