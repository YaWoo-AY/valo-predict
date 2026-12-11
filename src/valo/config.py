"""Project-wide settings. Override with environment variables where noted."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("VALO_ROOT", Path(__file__).resolve().parents[2]))
DATA_DIR = ROOT / "data"
RAW_HTML_DIR = DATA_DIR / "raw_html"
BACKUP_DIR = DATA_DIR / "backups"       # daily database copies (VALO_BACKUP_DIR: an extra, off-PC folder)
LOG_DIR = DATA_DIR / "logs"
DB_PATH = Path(os.environ.get("VALO_DB", DATA_DIR / "valo.db"))

CONFIG_DIR = ROOT / "config"
EVENTS_CSV = CONFIG_DIR / "events.csv"
ELO_PARAMS_PATH = CONFIG_DIR / "elo_params.json"
MAP_MODEL_PATH = CONFIG_DIR / "map_model.json"
FROZEN_DIR = CONFIG_DIR / "frozen"
WEB_DIR = ROOT / "web"
SITE_DATA_DIR = WEB_DIR / "public" / "data"   # the website's JSON; logos go in its sibling logos/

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
