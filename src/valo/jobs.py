"""Multi-step jobs shared by several commands (scraping an event, refreshing the backtests)."""
from __future__ import annotations

import sqlite3
import sys

from valo import config, settings
from valo.dates import days_ago
from valo.events import read_events
from valo.load import load_match
from valo.parse.vlr_match import parse_match
from valo.scrape.fetch import BlockedError, Fetcher
from valo.scrape.vlr import event_matches_url, match_url, parse_event_match_list


def scrape_event(fetcher: Fetcher, conn: sqlite3.Connection, event_id: int, tier: int | None,
                 region: str | None, limit: int = 0, upcoming: bool = True) -> tuple[int, int, bool]:
    """Load every completed match of one event, and (by default) its upcoming matches.

    Returns (loaded, flagged, blocked). Upcoming pages change, so they are always re-downloaded;
    and a completed match whose cached page was saved before it finished is re-downloaded too.
    """
    listing = parse_event_match_list(fetcher.get(event_matches_url(event_id), refresh=True))
    done = [m for m in listing if m["completed"]][: limit or None]
    todo = [m for m in listing if not m["completed"]] if upcoming else []
    print(f"event {event_id}: {len(listing)} matches listed, {len(done)} completed"
          + (f", {len(todo)} upcoming" if todo else "") + " to load")
    loaded = flagged = 0
    try:
        for i, item in enumerate(done, start=1):
            rec = parse_match(fetcher.get(match_url(item["match_id"])), item["match_id"])
            if rec.status in ("upcoming", "forfeit") and rec.score_a is None:
                # cached before the match finished: fetch the finished page
                rec = parse_match(fetcher.get(match_url(item["match_id"]), refresh=True), item["match_id"])
            load_match(conn, rec, event_tier=tier, event_region=region)
            loaded += 1
            flagged += bool(rec.warnings)
            print(f"  [{i}/{len(done)}] {rec.match_id} {rec.team_a_name} {rec.score_a}-{rec.score_b} "
                  f"{rec.team_b_name}" + (f"  ({len(rec.warnings)} warnings)" if rec.warnings else ""))
        for item in todo:
            rec = parse_match(fetcher.get(match_url(item["match_id"]), refresh=True), item["match_id"])
            if rec.team_a_id is None or rec.team_b_id is None or rec.maps:
                continue   # teams not decided yet (TBD), or already under way
            rec.status = "upcoming"
            load_match(conn, rec, event_tier=tier, event_region=region)
            print(f"  upcoming {rec.match_id} {rec.date[:10] if rec.date else '?'} "
                  f"{rec.team_a_name} vs {rec.team_b_name}")
    except BlockedError as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return loaded, flagged, True
    return loaded, flagged, False


def active_events(conn: sqlite3.Connection, days: int = 21) -> list:
    """Events from the events file that can still change: no matches yet, upcoming matches,
    or a match in the last `days` days. Finished seasons are skipped (their pages are cached)."""
    cutoff = days_ago(days)
    out = []
    for e in read_events(config.EVENTS_CSV):
        last, upcoming = conn.execute(
            "SELECT MAX(date), SUM(status = 'upcoming') FROM matches WHERE event_id = ?", (e.event_id,)).fetchone()
        if last is None or (upcoming or 0) > 0 or last >= cutoff:
            out.append(e)
    return out


def refresh_backtests(conn: sqlite3.Connection, map_model: bool = True, verbose: bool = False):
    """Re-run the Elo backtest and (by default) the map-model backtest with the current settings,
    and store both. Returns (elo result, map-model result or None)."""
    from valo.evaluate import map_backtest as mb
    from valo.evaluate.backtest import load_dataset, run, save
    params = settings.load_elo_params()
    elo = run(load_dataset(conn), params)
    save(conn, elo)
    if not map_model:
        return elo, None
    ms = settings.load_map_settings()
    res = mb.run(conn, params, groups=ms.groups, C=ms.C, feature_cfg=ms.features, exclude=ms.exclude,
                 verbose=verbose)
    mb.save(conn, res, {"groups": ms.groups, "C": ms.C, "exclude": ms.exclude})
    return elo, res
