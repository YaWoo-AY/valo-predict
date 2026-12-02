"""Project-wide settings. Override with environment variables where noted."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("VALO_ROOT", Path(__file__).resolve().parents[2]))
DATA_DIR = ROOT / "data"
RAW_HTML_DIR = DATA_DIR / "raw_html"
DB_PATH = Path(os.environ.get("VALO_DB", DATA_DIR / "valo.db"))

VLR_BASE = "https://www.vlr.gg"

# Be polite: one request every few seconds, identify yourself, and cache everything.
REQUEST_DELAY_SECONDS = float(os.environ.get("VALO_DELAY", "3.0"))
REQUEST_TIMEOUT_SECONDS = 20
MAX_RETRIES = 3
USER_AGENT = os.environ.get(
    "VALO_USER_AGENT",
    "valo-predict/0.1 (personal research project; contact: set VALO_USER_AGENT with your email)",
)

# VLR's own "Night: ON" display setting. With it, VLR serves the dark-mode version of each team logo
# (e.g. Vitality's yellow bee instead of the black one), which suits this site's dark theme.
VLR_NIGHT_COOKIES = {"settings": "%7B%22dark_mode%22%3A1%7D"}
NIGHT_HTML_DIR = RAW_HTML_DIR / "night"   # night-mode pages cached apart from normal ones
