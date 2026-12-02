"""Command line: python -m valo <command> ...

  init-db                         create data/valo.db with the schema
  scrape-event EVENT [--tier N] [--region R] [--limit N]
                                  download (or reuse cached) match pages for an event and load them
  scrape-events [--file] [--limit N] [--dry-run]
                                  load every event in config/events.csv (include=1 rows)
  scrape-tier2 [--dry-run]        load newcomers' Challengers matches (tier 2, seeding only)
  tune-tier2                      score tier 2 seeding settings on the dev periods (changes nothing)
  reparse                         re-parse every cached match page into the database (no network)
  save-fixture MATCH_ID           copy a cached/downloaded match page into tests/fixtures/real/
  report [--category C]           row counts, coverage, and parse warnings grouped by category
  elo-backtest [--tune]           run (and optionally re-tune) the Elo baseline; prints the scores
  map-backtest [--ablate]         map model + veto model + series odds, scored against Elo
  predict TEAM_A TEAM_B [--bo 5]  pre-veto odds for any matchup, from the current state
  export [--mock-upcoming N]      write the website JSON (predictions, results, teams, metrics, meta)
  fetch-logos                     download missing team logos into web/public/logos (needs a reparse first)
  lock [--horizon 14]             lock predictions for upcoming matches (append-only; first lock counts)
  daily [--backtest] [--build-site] [--publish]
                                  the scheduled job: scrape, lock, export, (build), (publish)
  freeze NAME [--note]            save the current settings as a frozen version (never overwritten)
  holdout-report [--frozen v1]    score frozen vs current settings on 2027+ matches (the only holdout view)
  ratings [--region R] [--top N]  current Elo ratings
  purge-event EVENT_ID            delete an event and its matches from the database (cache kept)
"""
from __future__ import annotations

import argparse
import calendar
import os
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
                  limit: int = 0, upcoming: bool = True) -> tuple[int, int, bool]:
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
    for i, item in enumerate(done, start=1):
        try:
            html = fetcher.get(match_url(item["match_id"]))
            rec = parse_match(html, item["match_id"])
            if rec.status in ("upcoming", "forfeit") and rec.score_a is None:
                # cached before the match finished: fetch the finished page
                rec = parse_match(fetcher.get(match_url(item["match_id"]), refresh=True), item["match_id"])
        except BlockedError as exc:
            print(f"stopped: {exc}", file=sys.stderr)
            return loaded, flagged, True
        load_match(conn, rec, event_tier=tier, event_region=region)
        loaded += 1
        flagged += bool(rec.warnings)
        print(f"  [{i}/{len(done)}] {rec.match_id} {rec.team_a_name} {rec.score_a}-{rec.score_b} "
              f"{rec.team_b_name}" + (f"  ({len(rec.warnings)} warnings)" if rec.warnings else ""))
    for item in todo:
        try:
            rec = parse_match(fetcher.get(match_url(item["match_id"]), refresh=True), item["match_id"])
        except BlockedError as exc:
            print(f"stopped: {exc}", file=sys.stderr)
            return loaded, flagged, True
        if rec.team_a_id is None or rec.team_b_id is None or rec.maps:
            continue   # teams not decided yet (TBD), or already under way
        rec.status = "upcoming"
        load_match(conn, rec, event_tier=tier, event_region=region)
        print(f"  upcoming {rec.match_id} {rec.date[:10] if rec.date else '?'} {rec.team_a_name} vs {rec.team_b_name}")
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


def cmd_scrape_tier2(args) -> None:
    """Load Challengers / other non-partnered matches of newcomer teams, for seeding only.

    A newcomer is a team whose first partnered-league or international match is after the
    opening season (2023). For each, its tier 2 matches from the `--window` days before that
    first match are loaded as tier 2. They never enter Elo, training or the website.
    """
    from valo.scrape.vlr import parse_team_match_list, team_matches_url
    conn = connect()
    init_db(conn)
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
    for n, team in enumerate(rows, start=1):
        first = team["first"][:10]
        start = time.strftime("%Y-%m-%d", time.gmtime(
            calendar.timegm(time.strptime(first, "%Y-%m-%d")) - args.window * 86400))
        print(f"\n[{n}/{len(rows)}] {team['name']}: tier 2 matches {start} .. {first}")
        candidates: list[dict] = []
        for page in range(1, args.max_pages + 1):
            try:
                html = fetcher.get(team_matches_url(team["team_id"], page), refresh=True)
            except BlockedError as exc:
                print(f"stopped: {exc}", file=sys.stderr)
                return
            items = parse_team_match_list(html)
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
            try:
                rec = parse_match(fetcher.get(match_url(c["match_id"])), c["match_id"])
            except BlockedError as exc:
                print(f"stopped: {exc}", file=sys.stderr)
                return
            date = (rec.date or "")[:10]
            if (rec.event_id in tier1_events or rec.status != "completed" or not rec.maps
                    or not (start <= date < first)):
                skipped += 1
                continue
            load_match(conn, rec, event_tier=2, event_region=team["region"])
            known.add(rec.match_id)
            loaded += 1
            print(f"  + {date} {rec.team_a_name} {rec.score_a}-{rec.score_b} {rec.team_b_name}  ({rec.event_name})")
    print(f"\ndone: {loaded} tier 2 matches loaded, {skipped} skipped (tier 1, outside the window, or unplayed)")


def cmd_tune_tier2(args) -> None:
    """Score tier 2 seeding settings on the dev periods only (2024 + H1 2025). Prints; changes nothing."""
    from dataclasses import replace
    import numpy as np
    from valo.evaluate import map_backtest as mb
    from valo.evaluate.backtest import load_dataset, objective, run
    conn = connect()
    init_db(conn)
    data = load_dataset(conn)
    if not data.tier2:
        print("no tier 2 data yet: run `python -m valo scrape-tier2` first")
        return
    base = _load_elo_params()
    # Coverage: how many dev-period newcomers have any tier 2 record to seed from.
    from valo.ratings.tier2 import _day
    newcomers = conn.execute(
        """SELECT t.team_id, MIN(m.date) FROM teams t JOIN tier1_matches m ON t.team_id IN (m.team_a, m.team_b)
           AND m.status = 'completed' GROUP BY t.team_id HAVING MIN(m.date) >= '2024-01-01'
           AND MIN(m.date) < '2025-07-01'""").fetchall()
    covered = sum(1 for t, d in newcomers if data.tier2.team_record(t, _day(d), base.t2_window_days)[1] > 0)
    print(f"dev-period newcomers with tier 2 data: {covered} of {len(newcomers)}")
    if covered < len(newcomers) / 2:
        print("  (too few to judge yet: run the full `scrape-tier2` first)")

    # A positive seed lifts most newcomers (they won their way up), so the base gap must be able
    # to grow with it: tune the two together. Objective: map log loss over 2024 + H1 2025.
    print("\nElo: seed scale x new-team gap (map log loss, 2024 + H1 2025; lower is better)")
    gaps = (0.0, 50.0, 100.0, 150.0, 200.0, 300.0)
    scales = (0.0, 0.25, 0.5, 0.75, 1.0)
    print("  gap \\ scale " + "".join(f"{sc:>9}" for sc in scales))
    scores = {}
    for gap in gaps:
        row = []
        for sc in scales:
            scores[(sc, gap)] = objective(run(data, replace(base, t2_scale=sc, new_team_gap=gap)))
            row.append(scores[(sc, gap)])
        print(f"  {gap:>11.0f} " + "".join(f"{x:>9.5f}" for x in row))
    best_scale, best_gap = min(scores, key=scores.get)
    no_seed_gap = min(gaps, key=lambda g: scores[(0.0, g)])
    print(f"  -> best: scale {best_scale}, gap {best_gap:.0f} ({scores[(best_scale, best_gap)]:.5f}); "
          f"best without a seed: gap {no_seed_gap:.0f} ({scores[(0.0, no_seed_gap)]:.5f})")

    groups, C, fcfg, exclude = _load_map_settings()
    elo = replace(base, t2_scale=best_scale, new_team_gap=best_gap)
    print(f"\nMap model on valid (Jan-Jun 2025): player seed discount, with scale {best_scale}, gap {best_gap:.0f}")
    ref = None
    for disc in (0.0, 0.25, 0.5, 0.75):
        res = mb.run(conn, elo, groups=groups, C=C, verbose=False, exclude=exclude,
                     feature_cfg=replace(fcfg, t2_player_discount=disc))
        v = res.series_preds[res.series_preds["split"] == "valid"]
        p = v["p_pre"].clip(1e-9, 1 - 1e-9).to_numpy()
        y = v["a_won"].to_numpy()
        ll = -(y * np.log(p) + (1 - y) * np.log(1 - p))
        m = res.map_preds[res.map_preds["split"] == "valid"]
        q = m["p_map"].clip(1e-9, 1 - 1e-9).to_numpy()
        z = m["y"].to_numpy()
        mll = -(z * np.log(q) + (1 - z) * np.log(1 - q))
        if ref is None:
            ref = ll
        d = ll - ref
        print(f"  discount {disc:<5} series {ll.mean():.4f} ({d.mean():+.4f} +/- {d.std(ddof=1) / len(d) ** 0.5:.4f})"
              f"   map {mll.mean():.4f}")
    print("\nNothing was changed. Pick settings from these dev-period numbers only; then freeze them as v4.")


def cmd_reparse(args) -> None:
    """Re-parse every cached match page. Only events in the events file (include=1) are kept."""
    conn = connect()
    init_db(conn)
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
        m = pattern.match(path.name)
        if n % 100 == 0:
            elapsed = time.monotonic() - started
            left = elapsed / n * (len(paths) - n)
            print(f"  {n}/{len(paths)}  ({elapsed / 60:.1f} min elapsed, ~{left / 60:.1f} min left)", flush=True)
        rec = parse_match(path.read_text(encoding="utf-8"), int(m.group(1)))
        spec = events.get(rec.event_id)
        if spec is None and rec.event_id in tier2_events:
            load_match(conn, rec, event_tier=2)
            loaded += 1
            continue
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
    print("\ntest = Jul 2025-2026, SPENT: examined while diagnosing misses, so no longer an unbiased score.")
    print("Choose changes on train/valid; confirm them with `python -m valo holdout-report` on 2027+ matches.")


def cmd_map_backtest(args) -> None:
    from valo.evaluate import map_backtest as mb
    from valo.evaluate.backtest import load_dataset, run as elo_run, save as elo_save
    conn = connect()
    init_db(conn)
    params = _load_elo_params()
    if args.ablate:
        print("ablation on the validation period (Jan-Jun 2025); positive change = the group helps")
        _, C, fcfg, _ = _load_map_settings()
        df = mb.ablate(conn, params, C=C, feature_cfg=fcfg)
        for r in df.itertuples():
            print(f"  {r.variant:22} log loss {r.log_loss:.4f}  change {r.change:+.4f} +/- {r.se:.4f}")
        return
    if conn.execute("SELECT COUNT(*) FROM bt_map_predictions WHERE model = 'elo'").fetchone()[0] == 0:
        print("no Elo baseline yet: running it first")
        elo_save(conn, elo_run(load_dataset(conn), params))
    groups, C, fcfg, exclude = _load_map_settings()
    groups = args.groups.split(",") if args.groups else groups
    C = args.C if args.C is not None else C
    print(f"map model features: {', '.join(groups)}" + (f" minus {', '.join(exclude)}" if exclude else "")
          + "  (monthly refits; takes about a minute)")
    res = mb.run(conn, params, groups=groups, C=C, feature_cfg=fcfg, exclude=exclude)
    run_id = mb.save(conn, res, {"groups": groups, "C": C, "exclude": exclude})
    print(f"\nmap model vs Elo (run {run_id}); coin flip log loss = 0.6931")
    print(f"{'split':6} {'prediction':12} {'n':>5} {'log loss':>9} {'brier':>7} {'acc':>6} {'ECE':>6}")
    for split in mb.SCORED_SPLITS:
        for kind, m in mb.compare_to_elo(conn, res, split).items():
            print(f"{split:6} {kind:12} {m['n']:>5} {m['log_loss']:>9.4f} {m['brier']:>7.4f} "
                  f"{m['accuracy']:>6.3f} {m['ece']:>6.3f}")
    print("\ntest = Jul 2025-2026, SPENT (examined while diagnosing misses). Decide on valid; confirm on the holdout.")
    v = res.veto_ll
    if v["steps"]:
        print(f"\nveto model, test: {v['model'] / v['steps']:.3f} log-likelihood per choice "
              f"(uniform guess {v['uniform'] / v['steps']:.3f})")
    print("\nweights (standardised):")
    for f, w in sorted(res.coefficients.items(), key=lambda kv: -abs(kv[1])):
        print(f"  {f:20} {w:+.3f}")


MAP_MODEL_PATH = config.ROOT / "config" / "map_model.json"
FROZEN_DIR = config.ROOT / "config" / "frozen"


def _load_map_settings():
    from valo.features.build import FeatureConfig
    from valo.evaluate import map_backtest as mb
    raw = json.loads(MAP_MODEL_PATH.read_text(encoding="utf-8")) if MAP_MODEL_PATH.exists() else {}
    return (raw.get("groups", mb.DEFAULT_GROUPS), float(raw.get("C", 0.03)),
            FeatureConfig(**raw.get("features", {})), raw.get("exclude", []))


def cmd_freeze(args) -> None:
    from valo.evaluate.holdout import freeze, model_config
    groups, C, fcfg, exclude = _load_map_settings()
    path = FROZEN_DIR / f"{args.name}.json"
    rec = freeze(path, args.name, model_config(_load_elo_params(), groups, C, fcfg, exclude), args.note or "")
    print(f"froze {args.name} at {rec['frozen_at']} -> {path}")


def cmd_holdout_report(args) -> None:
    from valo.evaluate.holdout import MIN_HOLDOUT_SERIES, compare, holdout_predictions, load_frozen, model_config
    conn = connect()
    init_db(conn)
    frozen_path = FROZEN_DIR / f"{args.frozen}.json"
    if not frozen_path.exists():
        print(f"no frozen version at {frozen_path}: run `python -m valo freeze {args.frozen}` first")
        return
    frozen_cfg = load_frozen(frozen_path)
    groups, C, fcfg, exclude = _load_map_settings()
    cand_cfg = model_config(_load_elo_params(), groups, C, fcfg, exclude)
    n = conn.execute("SELECT COUNT(*) FROM tier1_matches WHERE date >= '2027-01-01' AND status = 'completed'").fetchone()[0]
    print(f"holdout: {n} completed matches from 2027-01-01 (frozen {args.frozen}, {frozen_cfg['frozen_at'][:10]})")
    if n == 0:
        print("nothing to score yet: scrape the 2027 events, then re-run")
        return
    print("scoring the frozen version and the current candidate (two full walk-forwards)...")
    rows = compare(holdout_predictions(conn, frozen_cfg), holdout_predictions(conn, cand_cfg))
    print(f"\n{'prediction':20} {'n':>5} {args.frozen:>9} {'candidate':>10} {'diff':>8} {'+/-':>7}")
    for r in rows:
        if not r["n"]:
            print(f"{r['kind']:20} {0:>5}")
            continue
        print(f"{r['kind']:20} {r['n']:>5} {r['frozen']:>9.4f} {r['candidate']:>10.4f} {r['diff']:>+8.4f} {r['se']:>7.4f}")
    series_n = next((r["n"] for r in rows if r["kind"].startswith("series (pre")), 0)
    print("\nnegative diff = the candidate is better. A fix counts as proven when diff is below zero by")
    print("about 2 standard errors" + (f"; with only {series_n} series that is unlikely yet: wait for more matches."
                                       if series_n < MIN_HOLDOUT_SERIES else "."))


def _current_version_name(groups, C, fcfg, exclude) -> str:
    """The frozen version whose settings equal the current ones, else 'unfrozen candidate'."""
    from valo.evaluate.holdout import load_frozen, model_config
    from valo.evaluate.holdout import _parts
    current = model_config(_load_elo_params(), groups, C, fcfg, exclude)
    for path in sorted(FROZEN_DIR.glob("*.json")):
        f = load_frozen(path)
        # Re-build through the dataclasses so settings added later take their (off) defaults.
        if model_config(*_parts(f)) == current:
            return f"{f['version']} (candidate)"
    return "unfrozen candidate"


def _predictor(conn):
    from valo.predict import Predictor
    groups, C, fcfg, exclude = _load_map_settings()
    return Predictor(conn, _load_elo_params(), groups, C, fcfg, exclude)


def cmd_predict(args) -> None:
    conn = connect()
    init_db(conn)
    pred = _predictor(conn)
    r = pred.predict(args.team_a, args.team_b, args.bo)
    a, b = r["team_a"].name, r["team_b"].name
    print(f"{a} vs {b}, Bo{args.bo} (data up to {pred.data_cutoff[:10]})")
    print(f"  {a} wins: {r['p_win']:.1%}    {b} wins: {1 - r['p_win']:.1%}")
    print("  scores: " + ", ".join(f"{x}-{y} {q:.0%}" for (x, y), q in r["scores"].items()))
    print("  maps most likely played: " + ", ".join(
        f"{mp} {m['p_selected']:.0%}" for mp, m in sorted(r["maps"].items(), key=lambda kv: -kv[1]["p_selected"])[:4]))
    for x in r["reasons"]:
        print(f"  reason: {x['team']}, {x['factor']}")


def cmd_export(args) -> None:
    from pathlib import Path
    from valo.export import write_json as wj
    conn = connect()
    init_db(conn)
    out = Path(args.out)
    if args.schema:
        for p in wj.write_schemas(out / "schema"):
            print(f"wrote {p}")
    if conn.execute("SELECT COUNT(*) FROM bt_series_predictions WHERE model = 'map_lr'").fetchone()[0] == 0:
        print("no map-model backtest yet: run `python -m valo map-backtest` first")
        return
    pred = _predictor(conn)
    groups, C, fcfg, exclude = _load_map_settings()
    predictions = wj.predictions_file(conn, pred, mock_upcoming=args.mock_upcoming)
    results = wj.results_file(conn)
    teams = wj.teams_file(conn, pred, logos_dir=wj.logos_dir_for(out))
    missing = sum(1 for t in teams.teams if t.logo is None)
    metrics = wj.metrics_file(conn)
    frozen = sorted(p.stem for p in FROZEN_DIR.glob("*.json"))
    counts = {"predictions": len(predictions.predictions), "results": len(results.results),
              "teams": len(teams.teams), **{f"matches_{k}": v for k, v in wj.split_counts(conn).items()}}
    meta = wj.meta_file(conn, pred, _current_version_name(groups, C, fcfg, exclude), frozen, counts)
    paths = wj.write_all(out, {"predictions.json": predictions, "results.json": results, "teams.json": teams,
                               "metrics.json": metrics, "meta.json": meta})
    for p in paths:
        print(f"wrote {p}  ({p.stat().st_size / 1024:.0f} KB)")
    real = sum(not p.mock for p in predictions.predictions)
    print(f"{real} upcoming predictions, {len(predictions.predictions) - real} mock; model {meta.model_version}")
    if missing:
        print(f"{missing} of {len(teams.teams)} teams have no logo file yet: run `python -m valo fetch-logos`")


def cmd_fetch_logos(args) -> None:
    from pathlib import Path
    from valo.export import write_json as wj
    from valo.features.build import _days
    conn = connect()
    init_db(conn)
    latest = conn.execute("SELECT MAX(date) FROM tier1_matches WHERE status = 'completed'").fetchone()[0]
    if latest is None:
        print("no matches yet")
        return
    ids = [t[0] for t in wj.active_teams(conn, wj._since(_days(latest), 400))]
    with_url = conn.execute(f"SELECT COUNT(*) FROM teams WHERE logo_url IS NOT NULL AND team_id IN "
                            f"({','.join('?' * len(ids))})", ids).fetchone()[0]
    if with_url == 0:
        print("no logo addresses in the database yet: run `python -m valo reparse` once first")
        return
    logos = wj.logos_dir_for(Path(args.out))
    print(f"{with_url} of {len(ids)} active teams have a logo address. Looking up each team's dark-mode logo "
          f"(once per team) and downloading missing ones to {logos}, one request every "
          f"{config.REQUEST_DELAY_SECONDS:g}s")
    new, blocked = wj.fetch_logos(conn, wj.night_fetcher(), logos, ids)
    print(f"{new} new logos" + ("; the image host refused a request, stopped" if blocked else ""))


def cmd_lock(args) -> None:
    from valo.live import lock_upcoming
    conn = connect()
    init_db(conn)
    groups, C, fcfg, exclude = _load_map_settings()
    version = _current_version_name(groups, C, fcfg, exclude)
    locked = lock_upcoming(conn, _predictor(conn), version, horizon_days=args.horizon)
    total = conn.execute("SELECT COUNT(*) FROM live_predictions").fetchone()[0]
    print(f"locked {len(locked)} new predictions with model {version} ({total} locked in total)")


def _active_events(conn, days: int = 21) -> list:
    """Events from the events file that can still change: no matches yet, upcoming matches,
    or a match in the last `days` days. Finished seasons are skipped (their pages are cached)."""
    cutoff = time.strftime("%Y-%m-%d", time.gmtime(time.time() - days * 86400))
    out = []
    for e in read_events(config.ROOT / "config" / "events.csv"):
        last, upcoming = conn.execute(
            "SELECT MAX(date), SUM(status = 'upcoming') FROM matches WHERE event_id = ?", (e.event_id,)).fetchone()
        if last is None or (upcoming or 0) > 0 or last >= cutoff:
            out.append(e)
    return out


def cmd_daily(args) -> None:
    """The scheduled job: scrape what can have changed, lock new predictions, export, and
    optionally rebuild the site and publish the data. Each step reports; a failing build or
    publish does not undo the earlier steps."""
    import subprocess
    from pathlib import Path
    from valo.export import write_json as wj
    from valo.live import lock_upcoming
    started = time.time()
    conn = connect()
    init_db(conn)
    print(f"=== daily run {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}")

    if not args.skip_scrape:
        events = _active_events(conn)
        print(f"\n[1/5] scrape: {len(events)} active events")
        fetcher = Fetcher()
        for e in events:
            _, _, blocked = _scrape_event(fetcher, conn, e.event_id, e.tier, e.region)
            if blocked:
                print("  the site refused a request: stopping the scrape; the rest of the run continues")
                break
        latest = conn.execute("SELECT MAX(date) FROM tier1_matches WHERE status = 'completed'").fetchone()[0]
        if latest:
            from valo.features.build import _days
            ids = [t[0] for t in wj.active_teams(conn, wj._since(_days(latest), 400))]
            new, blocked = wj.fetch_logos(conn, wj.night_fetcher(), wj.logos_dir_for(Path(args.out)), ids)
            if new or blocked:
                print(f"  logos: {new} new" + (" (the image host refused a request)" if blocked else ""))
    else:
        print("\n[1/5] scrape: skipped")

    last_bt = conn.execute("SELECT MAX(created_at) FROM bt_runs WHERE model = 'map_lr'").fetchone()[0]
    stale = args.backtest_every_days and (last_bt is None or last_bt < time.strftime(
        "%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - args.backtest_every_days * 86400)))
    if args.backtest or stale:
        from valo.evaluate import map_backtest as mb
        from valo.evaluate.backtest import load_dataset, run as elo_run, save as elo_save
        print("\n[2/5] backtests: refreshing Elo and map-model backtests")
        params = _load_elo_params()
        elo_save(conn, elo_run(load_dataset(conn), params))
        groups, C, fcfg, exclude = _load_map_settings()
        mb.save(conn, mb.run(conn, params, groups=groups, C=C, feature_cfg=fcfg, exclude=exclude, verbose=False),
                {"groups": groups, "C": C, "exclude": exclude})
    else:
        print("\n[2/5] backtests: skipped (add --backtest, e.g. weekly)")

    groups, C, fcfg, exclude = _load_map_settings()
    version = _current_version_name(groups, C, fcfg, exclude)
    pred = _predictor(conn)
    locked = lock_upcoming(conn, pred, version, horizon_days=args.horizon)
    print(f"\n[3/5] lock: {len(locked)} new predictions locked with model {version}")

    out = Path(args.out)
    if conn.execute("SELECT COUNT(*) FROM bt_series_predictions WHERE model = 'map_lr'").fetchone()[0] == 0:
        print("\n[4/5] export: skipped: no map-model backtest yet (run once with --backtest)")
    else:
        from valo.live import pending
        # Between events there are no real upcoming matches: show hypothetical ones (badged
        # "mock", never locked or scored) so the site is not empty. They stop once real ones exist.
        mocks = args.mock_upcoming or (args.mock_when_empty if not pending(conn) else 0)
        predictions = wj.predictions_file(conn, pred, mock_upcoming=mocks)
        results, metrics = wj.results_file(conn), wj.metrics_file(conn)
        teams = wj.teams_file(conn, pred, logos_dir=wj.logos_dir_for(out))
        counts = {"predictions": len(predictions.predictions), "results": len(results.results),
                  "teams": len(teams.teams), **{f"matches_{k}": v for k, v in wj.split_counts(conn).items()}}
        meta = wj.meta_file(conn, pred, version, sorted(p.stem for p in FROZEN_DIR.glob("*.json")), counts)
        wj.write_all(out, {"predictions.json": predictions, "results.json": results, "teams.json": teams,
                           "metrics.json": metrics, "meta.json": meta})
        live = metrics.live
        real = sum(not p.mock for p in predictions.predictions)
        print(f"\n[4/5] export: {real} upcoming" + (f" (+{mocks} mock, no real matches yet)" if mocks else "")
              + f", {live.n if live else 0} live results, written to {out}")

    if args.build_site:
        web = config.ROOT / "web"
        print("\n[5/5] site: npm run build")
        r = subprocess.run(["npm", "run", "build"], cwd=web, shell=os.name == "nt", capture_output=True, text=True)
        print("  build ok" if r.returncode == 0 else f"  BUILD FAILED\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    if args.publish:
        _publish(out)
    print(f"\n=== done in {time.time() - started:.0f}s")


def _publish(out) -> None:
    """Commit the exported data and push it; the GitHub workflow rebuilds and deploys the site."""
    import subprocess
    root = str(config.ROOT)

    def git(*a):
        return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True)

    from valo.export.write_json import logos_dir_for
    for path in (out, logos_dir_for(out)):
        if path.exists():
            git("add", str(path.relative_to(config.ROOT)) if path.is_relative_to(config.ROOT) else str(path))
    if git("diff", "--cached", "--quiet").returncode == 0:
        print("  publish: no data changes to commit")
        return
    msg = f"data: daily update {time.strftime('%Y-%m-%d %H:%M', time.gmtime())} UTC"
    r = git("commit", "-m", msg)
    if r.returncode != 0:
        print(f"  publish: commit failed\n{r.stdout}{r.stderr}")
        return
    r = git("push")
    print("  publish: pushed" if r.returncode == 0 else f"  publish: PUSH FAILED (data is committed locally)\n{r.stderr}")


def cmd_ratings(args) -> None:
    conn = connect()
    init_db(conn)
    rows = conn.execute(
        """SELECT t.name, COALESCE(t.region, '?') AS region, r.rating + r.region_strength AS strength, r.maps_played,
                  (SELECT MAX(date) FROM tier1_matches m WHERE m.team_a = t.team_id OR m.team_b = t.team_id) AS last_played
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
    t2 = sub.add_parser("scrape-tier2")
    t2.add_argument("--since", default="2024-01-01", help="newcomers: first tier 1 match on or after this date")
    t2.add_argument("--window", type=int, default=365, help="days of tier 2 history before the first tier 1 match")
    t2.add_argument("--max-pages", type=int, default=6, help="history pages per team (newest first)")
    t2.add_argument("--limit-teams", type=int, default=0, help="only the first N newcomers (for testing)")
    t2.add_argument("--dry-run", action="store_true", help="list the newcomer teams without downloading")
    t2.set_defaults(fn=cmd_scrape_tier2)
    tt = sub.add_parser("tune-tier2")
    tt.set_defaults(fn=cmd_tune_tier2)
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
    mbp.add_argument("--C", type=float, default=None, help="logistic regression regularisation")
    mbp.add_argument("--ablate", action="store_true", help="drop-one-group ablation on the validation period")
    mbp.set_defaults(fn=cmd_map_backtest)
    pr = sub.add_parser("predict")
    pr.add_argument("team_a")
    pr.add_argument("team_b")
    pr.add_argument("--bo", type=int, default=3, choices=[3, 5])
    pr.set_defaults(fn=cmd_predict)
    ex = sub.add_parser("export")
    ex.add_argument("--out", default=str(config.ROOT / "web" / "public" / "data"))
    ex.add_argument("--mock-upcoming", type=int, default=0, help="add N hypothetical matchups (flagged mock)")
    ex.add_argument("--schema", action="store_true", help="also write JSON Schema files to OUT/schema/")
    ex.set_defaults(fn=cmd_export)
    fl = sub.add_parser("fetch-logos")
    fl.add_argument("--out", default=str(config.ROOT / "web" / "public" / "data"),
                    help="the data folder; logos go in its sibling folder logos/")
    fl.set_defaults(fn=cmd_fetch_logos)
    lk = sub.add_parser("lock")
    lk.add_argument("--horizon", type=float, default=14, help="lock matches starting within this many days")
    lk.set_defaults(fn=cmd_lock)
    dl = sub.add_parser("daily")
    dl.add_argument("--skip-scrape", action="store_true")
    dl.add_argument("--backtest", action="store_true", help="also refresh both backtests (slower; weekly is enough)")
    dl.add_argument("--backtest-every-days", type=float, default=0,
                    help="refresh the backtests when the last one is older than this (0 = only with --backtest)")
    dl.add_argument("--horizon", type=float, default=14)
    dl.add_argument("--out", default=str(config.ROOT / "web" / "public" / "data"))
    dl.add_argument("--mock-upcoming", type=int, default=0, help="always add N hypothetical matchups")
    dl.add_argument("--mock-when-empty", type=int, default=0,
                    help="add N hypothetical matchups only while there are no real upcoming matches")
    dl.add_argument("--build-site", action="store_true", help="run `npm run build` in web/ afterwards")
    dl.add_argument("--publish", action="store_true", help="git commit + push the exported data")
    dl.set_defaults(fn=cmd_daily)
    fz = sub.add_parser("freeze")
    fz.add_argument("name", help="version name, e.g. v1")
    fz.add_argument("--note", default="")
    fz.set_defaults(fn=cmd_freeze)
    hr = sub.add_parser("holdout-report")
    hr.add_argument("--frozen", default="v1")
    hr.set_defaults(fn=cmd_holdout_report)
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
