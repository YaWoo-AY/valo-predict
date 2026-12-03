"""Date helpers. Every date in the project is UTC: VLR's match times, locks, and file stamps.

Dates are stored as ISO strings ("2025-06-14" or "2025-06-14T18:00:00Z"); models work in
"days" (float days since 1970-01-01, UTC) so that decays and windows are simple arithmetic.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

ISO = "%Y-%m-%dT%H:%M:%SZ"
DAY = 86400


def now_iso() -> str:
    """The current UTC time, e.g. 2026-12-03T01:00:00Z."""
    return time.strftime(ISO, time.gmtime())


def to_day(date: str) -> float:
    """ISO date or datetime -> days since 1970-01-01. A date without a timezone is read as UTC
    (Python would otherwise read it in the computer's local time)."""
    dt = datetime.fromisoformat(date.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp() / DAY


def iso_from_day(day: float) -> str:
    """Days since 1970-01-01 -> ISO datetime."""
    return time.strftime(ISO, time.gmtime(day * DAY))


def date_from_day(day: float) -> str:
    """Days since 1970-01-01 -> ISO date (YYYY-MM-DD)."""
    return time.strftime("%Y-%m-%d", time.gmtime(day * DAY))


def shift(date: str, days: float) -> str:
    """An ISO datetime moved by `days` (negative: earlier)."""
    return iso_from_day(to_day(date) + days)


def days_ago(days: float) -> str:
    """The UTC date `days` before today (YYYY-MM-DD)."""
    return date_from_day(time.time() / DAY - days)


def from_now(days: float) -> str:
    """The UTC datetime `days` from now."""
    return iso_from_day(time.time() / DAY + days)
