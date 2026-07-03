"""VLR.gg URL helpers and match discovery.

The selectors here follow VLR.gg's page layout as of writing. If the site
changes, fix them here and re-run the parser over the cache: no re-downloading.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from valo.config import VLR_BASE

MATCH_HREF = re.compile(r"^/(\d+)/[\w\-]+")
EVENT_ID = re.compile(r"/event/(?:matches/)?(\d+)")


def event_matches_url(event_id: int) -> str:
    return f"{VLR_BASE}/event/matches/{event_id}/?series_id=all"


def match_url(match_id: int) -> str:
    return f"{VLR_BASE}/{match_id}"


def event_id_from_url(url: str) -> int:
    m = EVENT_ID.search(url)
    if not m:
        raise ValueError(f"no event id in {url}")
    return int(m.group(1))


def parse_event_match_list(html: str) -> list[dict]:
    """Return [{'match_id', 'url', 'completed'}] for every match on an event's matches page."""
    soup = BeautifulSoup(html, "lxml")
    out, seen = [], set()
    for a in soup.select("a.match-item, a.wf-module-item.match-item"):
        href = a.get("href", "")
        m = MATCH_HREF.match(href)
        if not m:
            continue
        match_id = int(m.group(1))
        if match_id in seen:
            continue
        seen.add(match_id)
        status = a.select_one(".ml-status")
        completed = bool(status and status.get_text(strip=True).lower() == "completed")
        out.append({"match_id": match_id, "url": VLR_BASE + href, "completed": completed})
    return out
