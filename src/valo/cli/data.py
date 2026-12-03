"""Data commands: database setup, scraping, re-parsing, reports."""
from __future__ import annotations

import json
import re
import shutil
import sys
import time

from valo import config
from valo.dates import date_from_day, to_day
from valo.db import open_db
from valo.events import read_events
from valo.jobs import scrape_event
from valo.load import load_match
from valo.parse.vlr_match import parse_match
from valo.scrape.fetch import BlockedError, Fetcher
from valo.scrape.vlr import event_id_from_url, match_url


def cmd_init_db(_args) -> None:
    open_db()
    print(f"database ready at {config.DB_PATH}")


def cmd_scrape_event(args) -> None:
    event_id = int(args.event) if args.event.isdigit() else event_id_from_url(args.event)
    _, flagged, _ = scrape_event(Fetcher(), open_db(), event_id, args.tier, args.region, args.limit)
    print(f"done; {flagged} matches flagged for a look (see: python -m valo report)")


def cmd_scrape_events(args) -> None:
    events = read_events(args.file)
    if args.dry_run:
        for e in events:
            print(f"{e.event_id:>5}  {e.region or 'international':13} tier {e.tier}  {e.url}  {e.note}")
        print(f"{len(events)} events would be loaded")
        return
    fetcher, conn = Fetcher(), open_db()
    total = total_flagged = 0
    for n, e in enumerate(events, start=1):
        print(f"\n=== {n}/{len(events)}  {e.url}")
        loaded, flagged, blocked = scrape_event(fetcher, conn, e.event_id, e.tier, e.region, args.limit)
        total += loaded
        total_flagged += flagged
        if blocked:
            print("stopping all events: the site refused a request. Wait, then re-run; cached pages are kept.")
            break
    print(f"\ndone: {total} matches loaded, {total_flagged} flagged (see: python -m valo report)")


def cmd_scrape_tier2(args) -> None:
    """Load Challengers / other non-partnered matches of newcomer teams, for seeding only.

    A newcomer is a team whose first partnered-league or international match is after the
    opening season (2023). For each, its tier 2 matches from the `--window` days before that
    first match are loaded as tier 2. They never enter Elo, training or the website.
    """
    from valo.scrape.vlr import parse_team_match_list, team_matches_url
    conn = open_db()
    tier1_events = {r[0] for r in conn.execute("SELECT event_id FROM events WHERE tier IS NULL OR tier = 1")}
    rows = conn.execute(
        """SELECT t.team_id, t.name, t.region, MIN(m.date) AS first FROM teams t
           JOIN tier1_matches m ON t.team_id IN (m.team_a, m.team_b) AND m.status = 'completed'
           GROUP BY t.team_id HAVING first >= ? ORDER BY first""", (args.since,)).fetchall()
    rows = [dict(zip(("team_id", "name", "region", "first"), r)) for r in rows][: args.limit_teams or None]
    print(f"{len(rows)} newcomer teams (first tier 1 match on or after {args.since}); window {args.window} days")
    if args.dry_run:
        for r in rows:
            print(f"  {r['first'][:10]}  {r['name']} ({r['region'] or '?'})")
        return
    fetcher = Fetcher()
    known = {r[0] for r in conn.execute("SELECT match_id FROM matches")}
    loaded = skipped = 0
    try:
        for n, team in enumerate(rows, start=1):
            first = team["first"][:10]
            start = date_from_day(to_day(first) - args.window)
            print(f"\n[{n}/{len(rows)}] {team['name']}: tier 2 matches {start} .. {first}")
            candidates: list[dict] = []
            for page in range(1, args.max_pages + 1):
                items = parse_team_match_list(fetcher.get(team_matches_url(team["team_id"], page), refresh=True))
                if not items:
                    break
                candidates += items
                dated = [i["date"] for i in items if i["date"]]
                if dated and max(dated) < start:
                    break   # newest-first listing: everything after this page is older still
            todo = [c for c in candidates if c["match_id"] not in known
                    and (c["date"] is None or start <= c["date"] < first)]
            print(f"  {len(candidates)} matches listed, {len(todo)} to check")
            for c in todo:
                rec = parse_match(fetcher.get(match_url(c["match_id"])), c["match_id"])
                date = (rec.date or "")[:10]
                if (rec.event_id in tier1_events or rec.status != "completed" or not rec.maps
                        or not (start <= date < first)):
                    skipped += 1
                    continue
                load_match(conn, rec, event_tier=2, event_region=team["region"])
                known.add(rec.match_id)
                loaded += 1
                print(f"  + {date} {rec.team_a_name} {rec.score_a}-{rec.score_b} {rec.team_b_name}  ({rec.event_name})")
    except BlockedError as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return
    print(f"\ndone: {loaded} tier 2 matches loaded, {skipped} skipped (tier 1, outside the window, or unplayed)")


def cmd_reparse(args) -> None:
    """Re-parse every cached match page. Only events in the events file (include=1) are kept."""
    conn = open_db()
    events = {e.event_id: e for e in read_events(args.file)}
    # Tier 2 events come from `scrape-tier2`, not the events file: keep their matches.
    tier2_events = {r[0] for r in conn.execute("SELECT event_id FROM events WHERE tier = 2")}
    pattern = re.compile(r"^(\d+)__")
    host_dir = config.RAW_HTML_DIR / "www.vlr.gg"
    loaded = skipped = showmatches = 0
    paths = [p for p in sorted(host_dir.glob("*.html")) if pattern.match(p.name)] if host_dir.exists() else []
    started = time.monotonic()
    print(f"re-parsing {len(paths)} cached match pages (about {len(paths) * 0.5 / 60:.0f} min)...", flush=True)
    for n, path in enumerate(paths, start=1):
        if n % 100 == 0:
            elapsed = time.monotonic() - started
            left = elapsed / n * (len(paths) - n)
            print(f"  {n}/{len(paths)}  ({elapsed / 60:.1f} min elapsed, ~{left / 60:.1f} min left)", flush=True)
        rec = parse_match(path.read_text(encoding="utf-8"), int(pattern.match(path.name).group(1)))
        spec = events.get(rec.event_id)
        if spec is None and rec.event_id in tier2_events:
            load_match(conn, rec, event_tier=2)
            loaded += 1
        elif spec is None:
            conn.execute("DELETE FROM matches WHERE match_id = ?", (rec.match_id,))
            skipped += 1
        else:
            showmatches += rec.status == "showmatch"
            load_match(conn, rec, event_tier=spec.tier, event_region=spec.region)
            loaded += 1
    conn.commit()
    print(f"re-parsed {loaded} cached match pages ({showmatches} showmatches left out); "
          f"{skipped} skipped because their event is not included in {args.file}")


def cmd_save_fixture(args) -> None:
    fetcher = Fetcher()
    url = match_url(args.match_id)
    fetcher.get(url)
    dest = config.ROOT / "tests" / "fixtures" / "real" / f"{args.match_id}.html"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(fetcher.cache_path(url), dest)
    print(f"saved {dest}")


def cmd_report(args) -> None:
    conn = open_db()
    for table in ["events", "teams", "players", "matches", "vetoes", "maps", "rounds", "player_map_stats"]:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"{table:18} {n:>7}")

    print("\nmatches by year and region:")
    rows = conn.execute(
        """SELECT substr(m.date, 1, 4) AS year, COALESCE(e.region, 'international') AS region, COUNT(*) AS n
           FROM tier1_matches m LEFT JOIN events e ON e.event_id = m.event_id
           GROUP BY year, region ORDER BY year, region"""
    ).fetchall()
    for r in rows:
        print(f"  {r['year']}  {r['region']:14} {r['n']:>5}")
    t2 = conn.execute("""SELECT COUNT(DISTINCT m.match_id), COUNT(DISTINCT e.event_id) FROM matches m
                         JOIN events e USING (event_id) WHERE e.tier = 2""").fetchone()
    if t2[0]:
        print(f"  tier 2 (seeding only): {t2[0]} matches in {t2[1]} events")

    total_maps = conn.execute("SELECT COUNT(*) FROM maps").fetchone()[0] or 1
    complete = conn.execute("SELECT COUNT(*) FROM maps WHERE stats_complete = 1").fetchone()[0]
    picked = conn.execute("SELECT COUNT(*) FROM maps WHERE picked_by IS NOT NULL").fetchone()[0]
    deciders = conn.execute(
        """SELECT COUNT(*) FROM maps m WHERE m.picked_by IS NULL AND EXISTS (
               SELECT 1 FROM vetoes v WHERE v.match_id = m.match_id AND v.action = 'decider' AND v.map = m.map_name)"""
    ).fetchone()[0]
    print(f"\nmaps with complete stats  {complete}/{total_maps} ({100 * complete / total_maps:.1f}%)")
    print(f"maps by picker            picked {picked}, decider {deciders}, "
          f"unknown {total_maps - picked - deciders} (no veto and no PICK marker)")

    examples: dict[str, list] = {}
    for r in conn.execute("SELECT match_id, parse_warnings FROM matches WHERE parse_warnings IS NOT NULL"):
        for w in json.loads(r["parse_warnings"]):
            examples.setdefault(w.split(":", 1)[0], []).append((r["match_id"], w))
    if examples:
        print("\nwarnings by category:")
        for cat, items in sorted(examples.items(), key=lambda kv: -len(kv[1])):
            print(f"  {cat:20} {len(items):>5}   e.g. {items[0][0]}")
        if args.category:
            print(f"\nall '{args.category}' warnings:")
            for mid, w in examples.get(args.category, []):
                print(f"  {mid}: {w}")


def cmd_purge_event(args) -> None:
    conn = open_db()
    with conn:
        n = conn.execute("DELETE FROM matches WHERE event_id = ?", (args.event_id,)).rowcount
        conn.execute("DELETE FROM map_pool WHERE event_id = ?", (args.event_id,))
        conn.execute("DELETE FROM events WHERE event_id = ?", (args.event_id,))
    print(f"removed event {args.event_id} and its {n} matches (cached pages are kept)")


def register(sub) -> None:
    sub.add_parser("init-db").set_defaults(fn=cmd_init_db)
    s = sub.add_parser("scrape-event")
    s.add_argument("event", help="VLR event id or URL")
    s.add_argument("--tier", type=int, default=1)
    s.add_argument("--region", default=None, help="americas / emea / pacific / china (omit for internationals)")
    s.add_argument("--limit", type=int, default=0, help="only the first N completed matches (for testing)")
    s.set_defaults(fn=cmd_scrape_event)
    e = sub.add_parser("scrape-events")
    e.add_argument("--file", default=str(config.EVENTS_CSV))
    e.add_argument("--limit", type=int, default=0, help="only the first N completed matches per event")
    e.add_argument("--dry-run", action="store_true", help="list the events without downloading")
    e.set_defaults(fn=cmd_scrape_events)
    t2 = sub.add_parser("scrape-tier2")
    t2.add_argument("--since", default="2024-01-01", help="newcomers: first tier 1 match on or after this date")
    t2.add_argument("--window", type=int, default=365, help="days of tier 2 history before the first tier 1 match")
    t2.add_argument("--max-pages", type=int, default=6, help="history pages per team (newest first)")
    t2.add_argument("--limit-teams", type=int, default=0, help="only the first N newcomers (for testing)")
    t2.add_argument("--dry-run", action="store_true", help="list the newcomer teams without downloading")
    t2.set_defaults(fn=cmd_scrape_tier2)
    rp = sub.add_parser("reparse")
    rp.add_argument("--file", default=str(config.EVENTS_CSV))
    rp.set_defaults(fn=cmd_reparse)
    f = sub.add_parser("save-fixture")
    f.add_argument("match_id", type=int)
    f.set_defaults(fn=cmd_save_fixture)
    r = sub.add_parser("report")
    r.add_argument("--category", help="list every warning in one category, e.g. pick-mismatch")
    r.set_defaults(fn=cmd_report)
    pe = sub.add_parser("purge-event")
    pe.add_argument("event_id", type=int)
    pe.set_defaults(fn=cmd_purge_event)
