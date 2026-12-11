"""Discord messages for health alerts.

Set VALO_DISCORD_WEBHOOK to a channel webhook (Discord: channel settings > Integrations > Webhooks).
The daily job messages when a check starts failing, when the failures change, once a day while
they persist, and once when everything is fine again. Nothing is sent on healthy runs.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from valo.dates import shift

REMIND_HOURS = 24
LIMIT = 1900                       # Discord's cap is 2000 characters per message


def webhook_url() -> str | None:
    value = os.environ.get("VALO_DISCORD_WEBHOOK", "").strip()
    return value or None


def send_discord(text: str, url: str | None = None, timeout: float = 10) -> str | None:
    """Post a message. Returns None on success, else why it failed (never raises)."""
    url = url or webhook_url()
    if not url:
        return "VALO_DISCORD_WEBHOOK is not set"
    body = json.dumps({"content": text[:LIMIT], "allowed_mentions": {"parse": []}}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "User-Agent": "valo-predict health checks",   # Discord refuses Python's default agent
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            return None
    except urllib.error.HTTPError as exc:
        return f"Discord answered {exc.code} {exc.reason}"
    except (urllib.error.URLError, OSError) as exc:
        return f"could not reach Discord: {exc}"


def decide(failing: list[str], previous: dict | None, now: str) -> str | None:
    """Which message this run needs: 'alert', 'reminder', 'recovered' or None.

    `previous` is the last health.json (its "failing" and "notified_at" fields)."""
    before = sorted((previous or {}).get("failing", []))
    failing = sorted(failing)
    if not failing:
        return "recovered" if before else None
    if failing != before:
        return "alert"
    last = (previous or {}).get("notified_at")
    if last is None or last <= shift(now, -REMIND_HOURS / 24):
        return "reminder"
    return None


def message(kind: str, checks: list, now: str) -> str:
    stamp = now[:16].replace("T", " ") + " UTC"
    if kind == "recovered":
        return f"✅ **valo-predict: all health checks pass again** ({stamp})"
    head = "🚨 **valo-predict health alert**" if kind == "alert" else "⏰ **valo-predict: still failing**"
    lines = [f"- **{c.name}**: {c.detail}" for c in checks if not c.ok]
    return f"{head} ({stamp})\n" + "\n".join(lines) + "\nDetails: data/logs/health.json and the latest daily log."
