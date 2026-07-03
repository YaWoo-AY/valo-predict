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
