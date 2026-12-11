"""Site commands: export the website data, logos, locking, and the scheduled daily job."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from valo import config, health, settings
from valo.dates import now_iso, shift
from valo.db import open_db
from valo.export import site
from valo.export import write_json as wj
from valo.scrape.fetch import Fetcher


def cmd_export(args) -> None:
    conn = open_db()
    out = Path(args.out)
    if args.schema:
        for p in wj.write_schemas(out / "schema"):
            print(f"wrote {p}")
    if not site.has_backtest(conn):
        print("no map-model backtest yet: run `python -m valo map-backtest` first")
        return
    s = site.export_site(conn, out, mock_upcoming=args.mock_upcoming)
    for p in s.paths:
        print(f"wrote {p}  ({p.stat().st_size / 1024:.0f} KB)")
    print(f"{s.upcoming} upcoming predictions, {s.mocks} mock; model {s.version}")
    if s.missing_logos:
        print(f"{s.missing_logos} of {s.teams} teams have no logo file yet: run `python -m valo fetch-logos`")


def cmd_fetch_logos(args) -> None:
    conn = open_db()
    ids = wj.active_team_ids(conn)
    if not ids:
        print("no matches yet")
        return
    with_url = conn.execute(f"SELECT COUNT(*) FROM teams WHERE logo_url IS NOT NULL AND team_id IN "
                            f"({','.join('?' * len(ids))})", ids).fetchone()[0]
    if with_url == 0:
        print("no logo addresses in the database yet: run `python -m valo reparse` once first")
        return
    out = Path(args.out)
    print(f"{with_url} of {len(ids)} active teams have a logo address. Looking up each team's dark-mode logo "
          f"(once per team) and downloading missing ones to {wj.logos_dir_for(out)}, one request every "
          f"{config.REQUEST_DELAY_SECONDS:g}s")
    new, blocked = site.update_logos(conn, out)
    print(f"{new} new logos" + ("; the image host refused a request, stopped" if blocked else ""))


def cmd_lock(args) -> None:
    from valo.live import lock_upcoming
    conn = open_db()
    version = settings.version_name()
    locked = lock_upcoming(conn, settings.make_predictor(conn), version, horizon_days=args.horizon)
    total = conn.execute("SELECT COUNT(*) FROM live_predictions").fetchone()[0]
    print(f"locked {len(locked)} new predictions with model {version} ({total} locked in total)")


def cmd_daily(args) -> None:
    """The scheduled job: scrape what can have changed, lock new predictions, export, and
    optionally rebuild the site and publish the data. Each step reports; a failing build or
    publish does not undo the earlier steps."""
    from valo.jobs import active_events, refresh_backtests, scrape_event
    from valo.live import lock_upcoming
    started = time.time()
    conn = open_db()
    out = Path(args.out)
    print(f"=== daily run {now_iso()[:16].replace('T', ' ')} UTC")

    loaded = flagged = 0
    blocked = False
    if not args.skip_scrape:
        events = active_events(conn)
        print(f"\n[1/5] scrape: {len(events)} active events")
        fetcher = Fetcher()
        for e in events:
            n, f, blocked = scrape_event(fetcher, conn, e.event_id, e.tier, e.region)
            loaded, flagged = loaded + n, flagged + f
            if blocked:
                print("  the site refused a request: stopping the scrape; the rest of the run continues")
                break
        new, logo_blocked = site.update_logos(conn, out)
        if new or logo_blocked:
            print(f"  logos: {new} new" + (" (the image host refused a request)" if logo_blocked else ""))
    else:
        print("\n[1/5] scrape: skipped")

    last_bt = conn.execute("SELECT MAX(created_at) FROM bt_runs WHERE model = 'map_lr'").fetchone()[0]
    stale = args.backtest_every_days and (
        last_bt is None or last_bt < shift(now_iso(), -args.backtest_every_days)[:19])
    if args.backtest or stale:
        print("\n[2/5] backtests: refreshing Elo and map-model backtests")
        refresh_backtests(conn)
    else:
        print("\n[2/5] backtests: skipped (add --backtest, e.g. weekly)")

    version = settings.version_name()
    pred = settings.make_predictor(conn)
    locked = lock_upcoming(conn, pred, version, horizon_days=args.horizon)
    print(f"\n[3/5] lock: {len(locked)} new predictions locked with model {version}")

    if not site.has_backtest(conn):
        print("\n[4/5] export: skipped: no map-model backtest yet (run once with --backtest)")
    else:
        s = site.export_site(conn, out, pred, version, mock_upcoming=args.mock_upcoming,
                             mock_when_empty=args.mock_when_empty)
        print(f"\n[4/5] export: {s.upcoming} upcoming" + (f" (+{s.mocks} mock, no real matches yet)" if s.mocks else "")
              + f", {s.live_results} live results, written to {out}")

    if not args.no_backup:
        _backup(conn)

    if args.build_site:
        print("\n[5/5] site: npm run build")
        r = subprocess.run(["npm", "run", "build"], cwd=config.WEB_DIR, shell=os.name == "nt",
                           capture_output=True, text=True)
        print("  build ok" if r.returncode == 0 else f"  BUILD FAILED\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    if args.publish:
        _publish(out)

    print("\nhealth:")
    checks = health.run_checks(conn, loaded=loaded, flagged=flagged, blocked=blocked,
                               scrape_skipped=args.skip_scrape)
    ok = health.report_and_notify(checks)
    print(f"\n=== done in {time.time() - started:.0f}s")
    if not ok:
        raise SystemExit(2)   # shows as "Last Run Result 0x2" in Task Scheduler


def _backup(conn) -> None:
    from valo.backup import backup
    try:
        b = backup(conn)
    except Exception as e:   # a failed backup must not stop the export or publish
        print(f"\nbackup: BACKUP FAILED: {e}")
        return
    print(f"\nbackup: {b.path.name} ({b.live_predictions} locked predictions)"
          + (f", {b.removed} old {'copy' if b.removed == 1 else 'copies'} removed" if b.removed else ""))
    if b.offsite:
        print(f"  off-PC copy: {b.offsite}")
    elif b.offsite_error:
        print(f"  off-PC copy FAILED: {b.offsite_error}")
    else:
        print("  no off-PC copy: set VALO_BACKUP_DIR to a synced folder (OneDrive, Google Drive, a USB drive)")


def cmd_backup(args) -> None:
    _backup(open_db())


def cmd_health(args) -> None:
    if args.test_discord:
        from valo import notify
        error = notify.send_discord("👋 valo-predict: test message. Health alerts will arrive here.")
        print("sent a test message to Discord" if error is None else f"Discord message FAILED: {error}")
        if error:
            raise SystemExit(1)
        return
    conn = open_db()
    checks = health.run_checks(conn, scrape_skipped=True)
    ok = health.print_report(checks)
    if not ok:
        raise SystemExit(2)


def _publish(out: Path) -> None:
    """Commit the exported data and logos and push them; the GitHub workflow rebuilds and deploys the site."""
    root = config.ROOT

    def git(*a):
        return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True)

    for path in (out, wj.logos_dir_for(out)):
        if path.exists():
            git("add", str(path.relative_to(root)) if path.is_relative_to(root) else str(path))
    if git("diff", "--cached", "--quiet").returncode == 0:
        print("  publish: no data changes to commit")
        return
    r = git("commit", "-m", f"data: daily update {now_iso()[:16].replace('T', ' ')} UTC")
    if r.returncode != 0:
        print(f"  publish: commit failed\n{r.stdout}{r.stderr}")
        return
    r = git("push")
    print("  publish: pushed" if r.returncode == 0 else f"  publish: PUSH FAILED (data is committed locally)\n{r.stderr}")


def register(sub) -> None:
    out_help = "the website's data folder; logos go in its sibling folder logos/"
    ex = sub.add_parser("export")
    ex.add_argument("--out", default=str(config.SITE_DATA_DIR), help=out_help)
    ex.add_argument("--mock-upcoming", type=int, default=0, help="add N hypothetical matchups (flagged mock)")
    ex.add_argument("--schema", action="store_true", help="also write JSON Schema files to OUT/schema/")
    ex.set_defaults(fn=cmd_export)
    fl = sub.add_parser("fetch-logos")
    fl.add_argument("--out", default=str(config.SITE_DATA_DIR), help=out_help)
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
    dl.add_argument("--out", default=str(config.SITE_DATA_DIR), help=out_help)
    dl.add_argument("--mock-upcoming", type=int, default=0, help="always add N hypothetical matchups")
    dl.add_argument("--mock-when-empty", type=int, default=0,
                    help="add N hypothetical matchups only while there are no real upcoming matches")
    dl.add_argument("--build-site", action="store_true", help="run `npm run build` in web/ afterwards")
    dl.add_argument("--publish", action="store_true", help="git commit + push the exported data")
    dl.add_argument("--no-backup", action="store_true", help="skip the database backup")
    dl.set_defaults(fn=cmd_daily)
    sub.add_parser("backup", help="copy the database to data/backups (and VALO_BACKUP_DIR)").set_defaults(fn=cmd_backup)
    hl = sub.add_parser("health", help="check for missed locks and a stale backup")
    hl.add_argument("--test-discord", action="store_true", help="send a test message to VALO_DISCORD_WEBHOOK")
    hl.set_defaults(fn=cmd_health)
