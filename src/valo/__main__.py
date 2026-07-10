"""Command line: python -m valo <command> ...

  init-db                         create data/valo.db with the schema
  scrape-event EVENT [--tier N] [--region R] [--limit N]
                                  download (or reuse cached) match pages for an event and load them
  scrape-events [--file] [--limit N] [--dry-run]
                                  load every event in config/events.csv (include=1 rows)
  reparse                         re-parse every cached match page into the database (no network)
  save-fixture MATCH_ID           copy a cached/downloaded match page into tests/fixtures/real/
  report [--category C]           row counts, coverage, and parse warnings grouped by category
  elo-backtest [--tune]           run (and optionally re-tune) the Elo baseline; prints the scores
  map-backtest [--ablate]         map model + veto model + series odds, scored against Elo
  ratings [--region R] [--top N]  current Elo ratings
  purge-event EVENT_ID            delete an event and its matches from the database (cache kept)
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import sys
import time

from valo import config
from valo.db import connect, init_db
from valo.events import read_events
from valo.load import load_match
from valo.parse.vlr_match import parse_match
from valo.scrape.fetch import BlockedError, Fetcher
from valo.scrape.vlr import event_id_from_url, event_matches_url, match_url, parse_event_match_list

log = logging.getLogger("valo")


def cmd_init_db(_args) -> None:
    init_db(connect())
    print(f"database ready at {config.DB_PATH}")


def _scrape_event(fetcher: Fetcher, conn, event_id: int, tier: int | None, region: str | None,
                  limit: int = 0) -> tuple[int, int, bool]:
    """Load every completed match of one event. Returns (loaded, flagged, blocked)."""
    listing = parse_event_match_list(fetcher.get(event_matches_url(event_id), refresh=True))
    done = [m for m in listing if m["completed"]][: limit or None]
    print(f"event {event_id}: {len(listing)} matches listed, {len(done)} completed to load")
    loaded = flagged = 0
    for i, item in enumerate(done, start=1):
        try:
            html = fetcher.get(match_url(item["match_id"]))
        except BlockedError as exc:
            print(f"stopped: {exc}", file=sys.stderr)
            return loaded, flagged, True
        rec = parse_match(html, item["match_id"])
        load_match(conn, rec, event_tier=tier, event_region=region)
        loaded += 1
        flagged += bool(rec.warnings)
        print(f"  [{i}/{len(done)}] {rec.match_id} {rec.team_a_name} {rec.score_a}-{rec.score_b} "
              f"{rec.team_b_name}" + (f"  ({len(rec.warnings)} warnings)" if rec.warnings else ""))
    return loaded, flagged, False


def cmd_scrape_event(args) -> None:
    event_id = int(args.event) if args.event.isdigit() else event_id_from_url(args.event)
    conn = connect()
    init_db(conn)
    _, flagged, _ = _scrape_event(Fetcher(), conn, event_id, args.tier, args.region, args.limit)
    print(f"done; {flagged} matches flagged for a look (see: python -m valo report)")


def cmd_scrape_events(args) -> None:
    events = read_events(args.file)
    if args.dry_run:
        for e in events:
            print(f"{e.event_id:>5}  {e.region or 'international':13} tier {e.tier}  {e.url}  {e.note}")
        print(f"{len(events)} events would be loaded")
        return
    fetcher, conn = Fetcher(), connect()
    init_db(conn)
    total = total_flagged = 0
    for n, e in enumerate(events, start=1):
        print(f"\n=== {n}/{len(events)}  {e.url}")
        loaded, flagged, blocked = _scrape_event(fetcher, conn, e.event_id, e.tier, e.region, args.limit)
        total += loaded
        total_flagged += flagged
        if blocked:
            print("stopping all events: the site refused a request. Wait, then re-run; cached pages are kept.")
            break
    print(f"\ndone: {total} matches loaded, {total_flagged} flagged (see: python -m valo report)")


def cmd_reparse(args) -> None:
    """Re-parse every cached match page. Only events in the events file (include=1) are kept."""
    conn = connect()
    init_db(conn)
    events = {e.event_id: e for e in read_events(args.file)}
    pattern = re.compile(r"^(\d+)__")
    host_dir = config.RAW_HTML_DIR / "www.vlr.gg"
    loaded = skipped = showmatches = 0
    paths = [p for p in sorted(host_dir.glob("*.html")) if pattern.match(p.name)] if host_dir.exists() else []
    started = time.monotonic()
    print(f"re-parsing {len(paths)} cached match pages (about {len(paths) * 0.5 / 60:.0f} min)...", flush=True)
    for n, path in enumerate(paths, start=1):
        m = pattern.match(path.name)
        if n % 100 == 0:
            elapsed = time.monotonic() - started
            left = elapsed / n * (len(paths) - n)
            print(f"  {n}/{len(paths)}  ({elapsed / 60:.1f} min elapsed, ~{left / 60:.1f} min left)", flush=True)
        rec = parse_match(path.read_text(encoding="utf-8"), int(m.group(1)))
        spec = events.get(rec.event_id)
        if spec is None:
            conn.execute("DELETE FROM matches WHERE match_id = ?", (rec.match_id,))
            skipped += 1
            continue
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
    conn = connect()
    init_db(conn)
    for table in ["events", "teams", "players", "matches", "vetoes", "maps", "rounds", "player_map_stats"]:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"{table:18} {n:>7}")

    print("\nmatches by year and region:")
    rows = conn.execute(
        """SELECT substr(m.date, 1, 4) AS year, COALESCE(e.region, 'international') AS region, COUNT(*) AS n
           FROM matches m LEFT JOIN events e ON e.event_id = m.event_id
           GROUP BY year, region ORDER BY year, region"""
    ).fetchall()
    for r in rows:
        print(f"  {r['year']}  {r['region']:14} {r['n']:>5}")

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

    counts: dict[str, int] = {}
    examples: dict[str, list] = {}
    for r in conn.execute("SELECT match_id, parse_warnings FROM matches WHERE parse_warnings IS NOT NULL"):
        for w in json.loads(r["parse_warnings"]):
            cat = w.split(":", 1)[0]
            counts[cat] = counts.get(cat, 0) + 1
            examples.setdefault(cat, []).append((r["match_id"], w))
    if counts:
        print("\nwarnings by category:")
        for cat, n in sorted(counts.items(), key=lambda kv: -kv[1]):
            print(f"  {cat:20} {n:>5}   e.g. {examples[cat][0][0]}")
        if args.category:
            print(f"\nall '{args.category}' warnings:")
            for mid, w in examples.get(args.category, []):
                print(f"  {mid}: {w}")


def cmd_purge_event(args) -> None:
    conn = connect()
    init_db(conn)
    with conn:
        n = conn.execute("DELETE FROM matches WHERE event_id = ?", (args.event_id,)).rowcount
        conn.execute("DELETE FROM map_pool WHERE event_id = ?", (args.event_id,))
        conn.execute("DELETE FROM events WHERE event_id = ?", (args.event_id,))
    print(f"removed event {args.event_id} and its {n} matches (cached pages are kept)")


ELO_PARAMS_PATH = config.ROOT / "config" / "elo_params.json"


def _load_elo_params():
    from valo.ratings.elo import EloParams
    if ELO_PARAMS_PATH.exists():
        raw = json.loads(ELO_PARAMS_PATH.read_text(encoding="utf-8"))
        return EloParams(**{k: v for k, v in raw.items() if not k.startswith("_")})
    return EloParams()


def cmd_elo_backtest(args) -> None:
    from valo.evaluate.backtest import load_dataset, run, save, tune
    conn = connect()
    init_db(conn)
    data = load_dataset(conn)
    print(f"{len(data.matches)} matches, {sum(len(m.maps) for m in data.matches)} maps")
    params = _load_elo_params()
    if args.tune:
        print("tuning on 2024 + H1 2025 (the test period is not used)...")
        params = tune(data, start=params)
        ELO_PARAMS_PATH.parent.mkdir(parents=True, exist_ok=True)
        ELO_PARAMS_PATH.write_text(json.dumps(
            {"_note": "Tuned by `python -m valo elo-backtest --tune` on map log loss over 2024 + H1 2025.",
             **params.to_dict()}, indent=2), encoding="utf-8")
        print(f"saved {ELO_PARAMS_PATH}")
    result = run(data, params)
    run_id = save(conn, result)

    print(f"\nElo backtest (run {run_id}); coin flip log loss = 0.6931")
    print(f"{'split':7} {'kind':12} {'n':>5} {'log loss':>9} {'brier':>7} {'acc':>6} {'ECE':>6}")
    for split in ("train", "valid", "test"):
        for kind, m in result.metrics(split).items():
            print(f"{split:7} {kind:12} {m['n']:>5} {m['log_loss']:>9.4f} {m['brier']:>7.4f} "
                  f"{m['accuracy']:>6.3f} {m['ece']:>6.3f}")
    print("\nThe test rows are the baseline every later model has to beat (Gate 2).")


def cmd_map_backtest(args) -> None:
    from valo.evaluate import map_backtest as mb
    from valo.evaluate.backtest import load_dataset, run as elo_run, save as elo_save
    conn = connect()
    init_db(conn)
    params = _load_elo_params()
    if args.ablate:
        print("ablation on the validation period (Jan-Jun 2025); positive change = the group helps")
        df = mb.ablate(conn, params)
        for r in df.itertuples():
            print(f"  {r.variant:22} log loss {r.log_loss:.4f}  change {r.change:+.4f} +/- {r.se:.4f}")
        return
    if conn.execute("SELECT COUNT(*) FROM bt_map_predictions WHERE model = 'elo'").fetchone()[0] == 0:
        print("no Elo baseline yet: running it first")
        elo_save(conn, elo_run(load_dataset(conn), params))
    groups = args.groups.split(",") if args.groups else mb.DEFAULT_GROUPS
    print(f"map model features: {', '.join(groups)}  (monthly refits; takes about a minute)")
    res = mb.run(conn, params, groups=groups, C=args.C)
    run_id = mb.save(conn, res, {"groups": groups, "C": args.C})
    print(f"\nmap model vs Elo (run {run_id}); coin flip log loss = 0.6931")
    print(f"{'split':6} {'prediction':12} {'n':>5} {'log loss':>9} {'brier':>7} {'acc':>6} {'ECE':>6}")
    for split in mb.SCORED_SPLITS:
        for kind, m in mb.compare_to_elo(conn, res, split).items():
            print(f"{split:6} {kind:12} {m['n']:>5} {m['log_loss']:>9.4f} {m['brier']:>7.4f} "
                  f"{m['accuracy']:>6.3f} {m['ece']:>6.3f}")
    v = res.veto_ll
    if v["steps"]:
        print(f"\nveto model, test: {v['model'] / v['steps']:.3f} log-likelihood per choice "
              f"(uniform guess {v['uniform'] / v['steps']:.3f})")
    print("\nweights (standardised):")
    for f, w in sorted(res.coefficients.items(), key=lambda kv: -abs(kv[1])):
        print(f"  {f:20} {w:+.3f}")


def cmd_ratings(args) -> None:
    conn = connect()
    init_db(conn)
    rows = conn.execute(
        """SELECT t.name, COALESCE(t.region, '?') AS region, r.rating + r.region_strength AS strength, r.maps_played,
                  (SELECT MAX(date) FROM matches m WHERE m.team_a = t.team_id OR m.team_b = t.team_id) AS last_played
           FROM team_ratings r JOIN teams t USING (team_id)
           WHERE r.model = 'elo' AND (? IS NULL OR t.region = ?)
           ORDER BY last_played >= ? DESC, strength DESC LIMIT ?""",
        (args.region, args.region, args.active_since, args.top)).fetchall()
    if not rows:
        print("no ratings yet: run `python -m valo elo-backtest` first")
        return
    print(f"{'#':>3} {'team':28} {'region':9} {'rating':>7} {'maps':>5}  last played")
    for i, r in enumerate(rows, start=1):
        print(f"{i:>3} {r['name'][:28]:28} {r['region']:9} {r['strength']:>7.0f} {r['maps_played']:>5}  {r['last_played'][:10]}")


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
    e = sub.add_parser("scrape-events")
    e.add_argument("--file", default=str(config.ROOT / "config" / "events.csv"))
    e.add_argument("--limit", type=int, default=0, help="only the first N completed matches per event")
    e.add_argument("--dry-run", action="store_true", help="list the events without downloading")
    e.set_defaults(fn=cmd_scrape_events)
    rp = sub.add_parser("reparse")
    rp.add_argument("--file", default=str(config.ROOT / "config" / "events.csv"))
    rp.set_defaults(fn=cmd_reparse)
    f = sub.add_parser("save-fixture")
    f.add_argument("match_id", type=int)
    f.set_defaults(fn=cmd_save_fixture)
    r = sub.add_parser("report")
    r.add_argument("--category", help="list every warning in one category, e.g. pick-mismatch")
    r.set_defaults(fn=cmd_report)
    eb = sub.add_parser("elo-backtest")
    eb.add_argument("--tune", action="store_true", help="re-tune parameters on 2024 + H1 2025 first")
    eb.set_defaults(fn=cmd_elo_backtest)
    mbp = sub.add_parser("map-backtest")
    mbp.add_argument("--groups", help="comma-separated feature groups (default: the chosen set)")
    mbp.add_argument("--C", type=float, default=0.03, help="logistic regression regularisation")
    mbp.add_argument("--ablate", action="store_true", help="drop-one-group ablation on the validation period")
    mbp.set_defaults(fn=cmd_map_backtest)
    rt = sub.add_parser("ratings")
    rt.add_argument("--region", choices=["americas", "emea", "pacific", "china"])
    rt.add_argument("--top", type=int, default=20)
    rt.add_argument("--active-since", default="2026-01-01", help="teams that played since this date come first")
    rt.set_defaults(fn=cmd_ratings)
    pe = sub.add_parser("purge-event")
    pe.add_argument("event_id", type=int)
    pe.set_defaults(fn=cmd_purge_event)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
