"""Copies of the database, made safely while it is open.

The database holds the only copy of the locked live predictions, so the daily job backs it up
after every run: into data/backups/, and, when VALO_BACKUP_DIR is set,
also into a folder off the PC's own disk (for example a OneDrive or Google Drive folder).
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from valo import config

KEEP_RECENT = 8      # the newest copies, whatever their day (a day of runs every 3 hours)
KEEP_DAYS = 30       # plus the newest copy of each of the last 30 days that have one
PREFIX = "valo-"


@dataclass
class BackupResult:
    path: Path                 # the new local copy
    offsite: Path | None       # its copy in VALO_BACKUP_DIR, if set and reachable
    offsite_error: str | None  # why the off-PC copy failed, if it did
    live_predictions: int      # locked predictions in the copy (checked against the source)
    removed: int               # older copies deleted by the keep rule


def offsite_dir() -> Path | None:
    value = os.environ.get("VALO_BACKUP_DIR", "").strip()
    return Path(value) if value else None


def backup(conn: sqlite3.Connection, dest: Path | None = None, keep_recent: int = KEEP_RECENT,
           keep_days: int = KEEP_DAYS, offsite: Path | None = None) -> BackupResult:
    """Copy the open database with SQLite's online backup (consistent even mid-write), check the
    copy, and prune old copies. Raises if the copy is damaged or is missing locked predictions."""
    dest = Path(dest or config.BACKUP_DIR)
    dest.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    path = dest / f"{PREFIX}{stamp}.db"
    tmp = path.with_suffix(".db.part")
    target = sqlite3.connect(tmp)
    try:
        conn.backup(target)
        ok = target.execute("PRAGMA quick_check").fetchone()[0]
        copied = target.execute("SELECT COUNT(*) FROM live_predictions").fetchone()[0]
    finally:
        target.close()
    source = conn.execute("SELECT COUNT(*) FROM live_predictions").fetchone()[0]
    if ok != "ok" or copied != source:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"backup check failed: quick_check={ok!r}, live predictions {copied} of {source}")
    tmp.replace(path)
    removed = _prune(dest, keep_recent, keep_days)

    offsite = offsite if offsite is not None else offsite_dir()
    copy, error = None, None
    if offsite is not None:
        try:
            offsite.mkdir(parents=True, exist_ok=True)
            copy = offsite / path.name
            shutil.copy2(path, copy)
            _prune(offsite, keep_recent, keep_days)
        except OSError as exc:      # a cloud folder may be offline: the local copy still stands
            copy, error = None, str(exc)
    return BackupResult(path, copy, error, copied, removed)


def to_keep(names: list[str], keep_recent: int = KEEP_RECENT, keep_days: int = KEEP_DAYS) -> set[str]:
    """The newest `keep_recent` copies, plus the newest copy of each of the `keep_days` most recent
    days. Names are valo-YYYYMMDD-HHMMSS.db, so sorting them sorts by time."""
    names = sorted(names)
    keep = set(names[-keep_recent:]) if keep_recent > 0 else set()
    newest_per_day: dict[str, str] = {}
    for n in names:
        newest_per_day[n[len(PREFIX):len(PREFIX) + 8]] = n
    days = sorted(newest_per_day)[-keep_days:] if keep_days > 0 else []
    return keep | {newest_per_day[d] for d in days}


def _prune(folder: Path, keep_recent: int, keep_days: int) -> int:
    copies = {p.name: p for p in folder.glob(f"{PREFIX}*.db")}
    old = set(copies) - to_keep(list(copies), keep_recent, keep_days)
    for name in old:
        copies[name].unlink()
    return len(old)
