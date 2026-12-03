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


def team_matches_url(team_id: int, page: int = 1) -> str:
    return f"{VLR_BASE}/team/matches/{team_id}/?group=completed&page={page}"


TEAM_ROW_DATE = re.compile(r"(\d{4})/(\d{2})/(\d{2})")


def parse_team_match_list(html: str) -> list[dict]:
    """[{'match_id', 'date' ('YYYY-MM-DD' or None)}] from a team's completed-matches page.

    Deliberately generic: any link shaped like a match page counts, and the date is read from
    the link's text when VLR shows one (as YYYY/MM/DD). Rows without a readable date are kept
    with date None; their date comes from the match page itself.
    """
    soup = BeautifulSoup(html, "lxml")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        m = MATCH_HREF.match(a["href"])
        if not m:
            continue
        match_id = int(m.group(1))
        if match_id in seen:
            continue
        seen.add(match_id)
        d = TEAM_ROW_DATE.search(a.get_text(" ", strip=True))
        out.append({"match_id": match_id, "date": f"{d.group(1)}-{d.group(2)}-{d.group(3)}" if d else None})
    return out


# ---- team page ---------------------------------------------------------------------------------
def team_url(team_id: int) -> str:
    return f"{VLR_BASE}/team/{team_id}/"


def logo_url(img) -> str | None:
    """A team logo <img>'s address as an absolute URL. None for VLR's generic placeholder
    (served from vlr.gg itself) and for a missing image; real logos are on owcdn.net."""
    src = (img.get("src") or "").strip() if img is not None else ""
    if src.startswith("//"):
        src = "https:" + src
    return src if src.startswith("https://") and "owcdn.net" in src else None


def parse_team_logo(html: str) -> str | None:
    """The logo in a team page's header."""
    return logo_url(BeautifulSoup(html, "lxml").select_one(".team-header-logo img"))
