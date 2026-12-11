"""Interval analysis, database backups and the daily health checks."""
from __future__ import annotations

import json
import sqlite3

import numpy as np
import pytest

from valo import health
from valo.backup import backup, to_keep
from valo.db import init_db
from valo.evaluate.significance import block_bootstrap, summarise_gain

NOW = "2027-03-10T12:00:00Z"


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    init_db(c)
    c.execute("INSERT INTO events (event_id, name, tier) VALUES (1, 'Masters', 1)")
    c.execute("INSERT INTO teams (team_id, name) VALUES (1, 'Alpha'), (2, 'Bravo')")
    c.commit()
    return c


def _match(conn, mid, date, status="completed", warnings=None):
    conn.execute("INSERT INTO matches (match_id, event_id, date, team_a, team_b, best_of, status, parse_warnings) "
                 "VALUES (?, 1, ?, 1, 2, 3, ?, ?)", (mid, date, status, warnings))
    conn.commit()


def _lock(conn, mid, date):
    conn.execute("INSERT INTO live_predictions VALUES (?, '2027-01-01T00:00:00Z', 'v3', ?, 1, 2, 3, 0.6, 0.55, '{}')",
                 (mid, date))
    conn.commit()


# --- interval analysis -------------------------------------------------------------------------

def test_block_bootstrap_resamples_whole_events():
    d = np.array([1.0, 1.0, -1.0, -1.0])
    groups = np.array([0, 0, 1, 1])
    means = block_bootstrap(d, groups, n_boot=2000, seed=1)
    assert set(np.round(means, 6)) <= {-1.0, 0.0, 1.0}      # events never split
    assert abs(means.mean()) < 0.1


def test_summarise_gain_interval_and_sample_size():
    rng = np.random.default_rng(0)
    d = rng.normal(-0.01, 0.17, 1200)
    groups = np.repeat(np.arange(40), 30)
    g = summarise_gain("test", d, groups, n_boot=2000)
    assert g.n_series == 1200 and g.n_events == 40
    assert g.ci_low < g.gain < g.ci_high
    assert 0 <= g.share_below_zero <= 1
    assert g.series_for_2se > 0
    assert summarise_gain("test", np.array([]), np.array([], dtype=int)) is None


# --- backups -----------------------------------------------------------------------------------

def test_backup_copies_checks_and_prunes(conn, tmp_path):
    _match(conn, 10, "2027-02-01T10:00:00Z")
    _lock(conn, 10, "2027-02-01T10:00:00Z")
    dest = tmp_path / "b"
    dest.mkdir()
    for i in range(5):                                    # older copies, one a day, oldest first by name
        (dest / f"valo-2026010{i}-000000.db").write_bytes(b"")
    r = backup(conn, dest=dest, keep_recent=1, keep_days=3, offsite=tmp_path / "cloud")
    assert r.path.exists() and r.live_predictions == 1 and r.removed == 3
    assert sorted(p.name for p in dest.glob("valo-*.db")) == [
        "valo-20260103-000000.db", "valo-20260104-000000.db", r.path.name]
    assert r.offsite is not None and r.offsite.read_bytes() == r.path.read_bytes()
    copy = sqlite3.connect(r.path)
    assert copy.execute("SELECT COUNT(*) FROM live_predictions").fetchone()[0] == 1


def test_backup_offsite_failure_keeps_local_copy(conn, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    r = backup(conn, dest=tmp_path / "b", offsite=blocker / "sub")
    assert r.path.exists() and r.offsite is None and r.offsite_error


def test_keep_rule_recent_plus_one_per_day():
    runs = [f"valo-202701{d:02d}-{h:02d}0000.db" for d in range(1, 11) for h in (0, 3, 6, 9, 12, 15, 18, 21)]
    keep = to_keep(runs, keep_recent=8, keep_days=5)
    assert set(runs[-8:]) <= keep                                    # the last day of runs
    assert {f"valo-202701{d:02d}-210000.db" for d in range(6, 11)} <= keep   # newest of each of 5 days
    assert len(keep) == 12
    assert to_keep(runs[:3], keep_recent=8, keep_days=30) == set(runs[:3])


# --- health checks -----------------------------------------------------------------------------

def test_missed_locks_only_counts_live_season(conn):
    _match(conn, 1, "2026-12-20T10:00:00Z")             # before the live record starts: ignored
    _match(conn, 2, "2027-03-05T10:00:00Z")             # locked
    _match(conn, 3, "2027-03-06T10:00:00Z")             # played without a lock
    _lock(conn, 2, "2027-03-05T10:00:00Z")
    c = health.missed_locks(conn, NOW)
    assert not c.ok and "1 match" in c.detail and "3" in c.detail
    _lock(conn, 3, "2027-03-06T10:00:00Z")
    assert health.missed_locks(conn, NOW).ok


def test_unlocked_soon(conn):
    _match(conn, 5, "2027-03-10T15:00:00Z", status="upcoming")
    _match(conn, 6, "2027-03-12T15:00:00Z", status="upcoming")   # not within 6 h
    c = health.unlocked_soon(conn, NOW)
    assert not c.ok and c.detail.endswith("5")
    _lock(conn, 5, "2027-03-10T15:00:00Z")
    assert health.unlocked_soon(conn, NOW).ok


def test_warning_rate_flags_a_jump(conn):
    for i in range(20):
        _match(conn, 100 + i, "2025-01-01", warnings='["x"]' if i == 0 else None)
    assert health.warning_rate(conn, loaded=10, flagged=1).ok
    assert not health.warning_rate(conn, loaded=10, flagged=6).ok
    assert health.warning_rate(conn, loaded=3, flagged=3).ok        # too few to judge


def test_scrape_and_backup_checks(tmp_path):
    assert not health.scrape_ran(blocked=True, skipped=False).ok
    assert health.scrape_ran(blocked=False, skipped=True).ok
    assert not health.recent_backup(NOW, tmp_path).ok
    (tmp_path / "valo-20270310-020000.db").write_bytes(b"")
    assert health.recent_backup(NOW, tmp_path).ok
    assert not health.recent_backup("2027-03-12T12:00:00Z", tmp_path).ok


def test_offsite_backup_check(tmp_path, monkeypatch):
    monkeypatch.delenv("VALO_BACKUP_DIR", raising=False)
    assert health.offsite_backup(NOW).ok                                # not set up: nothing to check
    assert not health.offsite_backup(NOW, tmp_path / "G-drive-offline").ok
    (tmp_path / "valo-20270310-020000.db").write_bytes(b"")
    monkeypatch.setenv("VALO_BACKUP_DIR", str(tmp_path))
    c = health.offsite_backup(NOW)
    assert c.ok and c.name == "off-PC backup"


def test_report_file(conn, tmp_path):
    checks = [health.Check("a", True, "fine"), health.Check("b", False, "broken")]
    p = health.write_report(checks, tmp_path / "health.json", now=NOW)
    data = json.loads(p.read_text())
    assert data["ok"] is False and [c["name"] for c in data["checks"]] == ["a", "b"]


# --- Discord alerts ----------------------------------------------------------------------------

def test_notify_decide():
    from valo.notify import decide
    assert decide([], None, NOW) is None                                         # healthy, nothing before
    assert decide(["backup"], None, NOW) == "alert"
    assert decide(["backup"], {"failing": ["backup"], "notified_at": "2027-03-10T06:00:00Z"}, NOW) is None
    assert decide(["backup"], {"failing": ["backup"], "notified_at": "2027-03-09T06:00:00Z"}, NOW) == "reminder"
    assert decide(["backup", "scrape"], {"failing": ["backup"], "notified_at": NOW}, NOW) == "alert"
    assert decide([], {"failing": ["backup"]}, NOW) == "recovered"


def test_report_and_notify_sends_once(monkeypatch, tmp_path):
    from valo import notify
    sent = []
    monkeypatch.setenv("VALO_DISCORD_WEBHOOK", "https://discord.invalid/hook")
    monkeypatch.setattr(notify, "send_discord", lambda text, url=None: sent.append(text))
    path = tmp_path / "health.json"
    bad = [health.Check("backup", False, "no database backup"), health.Check("scrape", True, "completed")]
    good = [health.Check("backup", True, "latest"), health.Check("scrape", True, "completed")]
    assert health.report_and_notify(bad, NOW, path) is False
    assert len(sent) == 1 and "health alert" in sent[0] and "backup" in sent[0] and "scrape" not in sent[0]
    health.report_and_notify(bad, "2027-03-10T15:00:00Z", path)                 # 3 h later: no repeat
    assert len(sent) == 1
    health.report_and_notify(bad, "2027-03-11T13:00:00Z", path)                 # a day later: reminder
    assert len(sent) == 2 and "still failing" in sent[1]
    assert health.report_and_notify(good, "2027-03-11T16:00:00Z", path) is True
    assert len(sent) == 3 and "pass again" in sent[2]
    health.report_and_notify(good, "2027-03-11T19:00:00Z", path)
    assert len(sent) == 3


def test_send_discord_reports_failures_without_raising(monkeypatch):
    from valo import notify
    monkeypatch.delenv("VALO_DISCORD_WEBHOOK", raising=False)
    assert "not set" in notify.send_discord("hi")
    assert notify.send_discord("hi", url="http://127.0.0.1:9/hook", timeout=2)   # nothing listens there
