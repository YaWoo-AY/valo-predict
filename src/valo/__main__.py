"""Command line: python -m valo <command> ...

  init-db                         create data/valo.db with the schema
  scrape-event EVENT [--tier N] [--region R] [--limit N]
                                  download (or reuse cached) match pages for an event and load them
  reparse                         re-parse every cached match page into the database (no network)
  save-fixture MATCH_ID           copy a cached/downloaded match page into tests/fixtures/real/
  report                          row counts and matches flagged with parse warnings
"""
from __future__ import annotations

import argparse
import logging
import re
import shutil
import sys

from valo import config
from valo.db import connect, init_db
from valo.load import load_match
from valo.parse.vlr_match import parse_match
from valo.scrape.fetch import BlockedError, Fetcher
from valo.scrape.vlr import event_id_from_url, event_matches_url, match_url, parse_event_match_list

log = logging.getLogger("valo")


def cmd_init_db(_args) -> None:
    init_db(connect())
    print(f"database ready at {config.DB_PATH}")


def cmd_scrape_event(args) -> None:
    event_id = int(args.event) if args.event.isdigit() else event_id_from_url(args.event)
    fetcher = Fetcher()
    conn = connect()
    init_db(conn)
    listing = parse_event_match_list(fetcher.get(event_matches_url(event_id), refresh=True))
    done = [m for m in listing if m["completed"]][: args.limit or None]
    print(f"event {event_id}: {len(listing)} matches listed, {len(done)} completed to load")
    flagged = 0
    for i, item in enumerate(done, start=1):
        try:
            html = fetcher.get(match_url(item["match_id"]))
        except BlockedError as exc:
            print(f"stopped: {exc}", file=sys.stderr)
            break
        rec = parse_match(html, item["match_id"])
        load_match(conn, rec, event_tier=args.tier, event_region=args.region)
        flagged += bool(rec.warnings)
        print(f"  [{i}/{len(done)}] {rec.match_id} {rec.team_a_name} {rec.score_a}-{rec.score_b} "
              f"{rec.team_b_name}" + (f"  ({len(rec.warnings)} warnings)" if rec.warnings else ""))
    print(f"done; {flagged} matches flagged for a look (see: python -m valo report)")


def cmd_reparse(_args) -> None:
    conn = connect()
    init_db(conn)
    pattern = re.compile(r"^(\d+)(?:__|_)")
    count = 0
    host_dir = config.RAW_HTML_DIR / "www.vlr.gg"
    for path in sorted(host_dir.glob("*.html")) if host_dir.exists() else []:
        m = pattern.match(path.name)
        if not m:
            continue  # event listings, robots, etc.
        rec = parse_match(path.read_text(encoding="utf-8"), int(m.group(1)))
        load_match(conn, rec)
        count += 1
    print(f"re-parsed {count} cached match pages")


def cmd_save_fixture(args) -> None:
    fetcher = Fetcher()
    url = match_url(args.match_id)
    fetcher.get(url)
    dest = config.ROOT / "tests" / "fixtures" / "real" / f"{args.match_id}.html"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(fetcher.cache_path(url), dest)
    print(f"saved {dest}")


def cmd_report(_args) -> None:
    conn = connect()
    init_db(conn)
    for table in ["events", "teams", "players", "matches", "vetoes", "maps", "rounds", "player_map_stats"]:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"{table:18} {n:>7}")
    rows = conn.execute(
        "SELECT match_id, parse_warnings FROM matches WHERE parse_warnings IS NOT NULL ORDER BY date DESC LIMIT 20"
    ).fetchall()
    if rows:
        print("\nmatches with parse warnings (latest 20):")
        for r in rows:
            print(f"  {r['match_id']}: {r['parse_warnings']}")


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="valo")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db").set_defaults(fn=cmd_init_db)
    s = sub.add_parser("scrape-event")
    s.add_argument("event", help="VLR event id or URL")
    s.add_argument("--tier", type=int, default=1)
    s.add_argument("--region", default=None, help="americas / emea / pacific / china (omit for internationals)")
    s.add_argument("--limit", type=int, default=0, help="only the first N completed matches (for testing)")
    s.set_defaults(fn=cmd_scrape_event)
    sub.add_parser("reparse").set_defaults(fn=cmd_reparse)
    f = sub.add_parser("save-fixture")
    f.add_argument("match_id", type=int)
    f.set_defaults(fn=cmd_save_fixture)
    sub.add_parser("report").set_defaults(fn=cmd_report)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
