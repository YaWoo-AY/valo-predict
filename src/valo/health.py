"""Health checks for the scheduled job: problems that would quietly damage the live record.

- a 2027+ match that was played without a locked prediction (a gap in the track record)
- a match starting soon whose prediction is still not locked
- the scrape was stopped (the site refused a request)
- a jump in parse warnings, which usually means VLR changed its page layout
- no database backup in the last day, on the PC or (when VALO_BACKUP_DIR is set) off it

`run_checks` returns plain results; the daily job prints them, writes data/logs/health.json and
exits with an error code when any check alerts, so Task Scheduler's "Last Run Result" shows it too.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

from valo import config
from valo.dates import now_iso, shift

LIVE_START = "2027-01-01"     # the live record starts with the 2027 season (docs/preregistration.md)
LOOKBACK_DAYS = 14
SOON_HOURS = 6


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


def missed_locks(conn: sqlite3.Connection, now: str, days: float = LOOKBACK_DAYS) -> Check:
    """Tier 1 matches from the live season, played in the last `days`, with no locked prediction."""
    if now < LIVE_START:
        return Check("missed locks", True, f"the live record starts on {LIVE_START}")
    since = max(LIVE_START, shift(now, -days))
    rows = conn.execute(
        """SELECT m.match_id, m.date FROM tier1_matches m
           WHERE m.status = 'completed' AND m.date >= ? AND m.date <= ?
             AND m.match_id NOT IN (SELECT match_id FROM live_predictions) ORDER BY m.date""",
        (since, now)).fetchall()
    if not rows:
        return Check("missed locks", True, f"every match played since {since[:10]} was locked in advance")
    ids = ", ".join(str(r[0]) for r in rows[:8]) + (" ..." if len(rows) > 8 else "")
    return Check("missed locks", False, f"{len(rows)} match(es) played without a locked prediction: {ids}")


def unlocked_soon(conn: sqlite3.Connection, now: str, hours: float = SOON_HOURS) -> Check:
    """Upcoming tier 1 matches with both teams known, starting within `hours`, not locked yet."""
    rows = conn.execute(
        """SELECT match_id FROM tier1_matches
           WHERE status = 'upcoming' AND team_a IS NOT NULL AND team_b IS NOT NULL
             AND date > ? AND date <= ? AND match_id NOT IN (SELECT match_id FROM live_predictions)""",
        (now, shift(now, hours / 24))).fetchall()
    if not rows:
        return Check("locks due", True, f"nothing starting within {hours:g} h is unlocked")
    return Check("locks due", False, f"{len(rows)} match(es) start within {hours:g} h with no lock: "
                                     + ", ".join(str(r[0]) for r in rows))


def warning_rate(conn: sqlite3.Connection, loaded: int, flagged: int) -> Check:
    """This run's share of matches with parse warnings, against the long-run share."""
    total, warned = conn.execute(
        "SELECT COUNT(*), SUM(parse_warnings NOT IN ('', '[]')) FROM tier1_matches WHERE status = 'completed'").fetchone()
    usual = (warned or 0) / total if total else 0.0
    if loaded < 5:
        return Check("parse warnings", True, f"{flagged} of {loaded} loaded matches flagged (too few to judge)")
    rate = flagged / loaded
    limit = max(2 * usual, usual + 0.25)
    ok = rate <= limit
    detail = f"{flagged} of {loaded} loaded matches flagged ({rate:.0%}; usual {usual:.0%})"
    return Check("parse warnings", ok, detail if ok else detail + ": VLR may have changed its page layout")


def scrape_ran(blocked: bool, skipped: bool) -> Check:
    if skipped:
        return Check("scrape", True, "skipped this run")
    if blocked:
        return Check("scrape", False, "stopped: the site refused a request; locks and exports used older data")
    return Check("scrape", True, "completed")


def recent_backup(now: str, folder: Path | None = None, max_age_hours: float = 26,
                  name: str = "backup") -> Check:
    folder = Path(folder or config.BACKUP_DIR)
    try:
        copies = sorted(folder.glob("valo-*.db")) if folder.exists() else []
    except OSError as exc:
        return Check(name, False, f"cannot read {folder}: {exc}")
    if not copies:
        return Check(name, False, f"no database backup in {folder}")
    stamp = copies[-1].stem.removeprefix("valo-")          # YYYYMMDD-HHMMSS, UTC
    made = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}T{stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}Z"
    ok = made >= shift(now, -max_age_hours / 24)
    return Check(name, ok, f"latest {copies[-1].name}" + ("" if ok else f", older than {max_age_hours:g} h"))


def offsite_backup(now: str, folder: Path | None = None) -> Check:
    """The off-PC copy (VALO_BACKUP_DIR): fails when the folder is missing, e.g. Google Drive
    for desktop is not running, or when its newest copy is stale."""
    from valo.backup import offsite_dir
    folder = folder or offsite_dir()
    if folder is None:
        return Check("off-PC backup", True, "not set up (set VALO_BACKUP_DIR to a synced folder)")
    return recent_backup(now, folder, name="off-PC backup")


def run_checks(conn: sqlite3.Connection, now: str | None = None, loaded: int = 0, flagged: int = 0,
               blocked: bool = False, scrape_skipped: bool = False) -> list[Check]:
    now = now or now_iso()
    return [scrape_ran(blocked, scrape_skipped), warning_rate(conn, loaded, flagged),
            missed_locks(conn, now), unlocked_soon(conn, now), recent_backup(now), offsite_backup(now)]


def report_path() -> Path:
    return config.LOG_DIR / "health.json"


def read_report(path: Path | None = None) -> dict | None:
    """The previous run's report, or None if there is none (or it can't be read)."""
    try:
        return json.loads(Path(path or report_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_report(checks: list[Check], path: Path | None = None, now: str | None = None,
                 notified_at: str | None = None) -> Path:
    """`notified_at`: when Discord was last told about the current failures (carried between runs)."""
    path = Path(path or report_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"checked_at": now or now_iso(), "ok": all(c.ok for c in checks),
                                "failing": [c.name for c in checks if not c.ok], "notified_at": notified_at,
                                "checks": [asdict(c) for c in checks]}, indent=2), encoding="utf-8")
    return path


def report_and_notify(checks: list[Check], now: str | None = None, path: Path | None = None) -> bool:
    """Print the checks, message Discord if this run needs it (see notify.decide), and write the
    report. Returns True when every check passed."""
    from valo import notify
    now = now or now_iso()
    ok = print_report(checks)
    previous = read_report(path)
    notified_at = (previous or {}).get("notified_at") if not ok else None
    kind = notify.decide([c.name for c in checks if not c.ok], previous, now)
    if kind and notify.webhook_url():
        error = notify.send_discord(notify.message(kind, checks, now))
        if error:
            print(f"  Discord message FAILED: {error}")
        else:
            print(f"  Discord: sent {kind} message")
            notified_at = now if not ok else None
    elif kind and not ok:
        print("  (set VALO_DISCORD_WEBHOOK to get these alerts on Discord)")
    print(f"  written to {write_report(checks, path, now, notified_at)}")
    return ok


def print_report(checks: list[Check]) -> bool:
    for c in checks:
        print(f"  {'ok   ' if c.ok else 'ALERT'}  {c.name}: {c.detail}")
    ok = all(c.ok for c in checks)
    print("  HEALTH OK" if ok else "  HEALTH ALERT: see the lines above")
    return ok
