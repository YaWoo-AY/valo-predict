"""Live predictions: locked before each match, scored after it.

Rules
- A prediction is locked for every upcoming tier 1 match whose two teams are known and which
  starts after `now`. One lock per match: the first one is the one that counts.
- The table is append-only (database triggers), so a locked prediction can never be edited
  or deleted, whatever the code does later.
- If the teams recorded for a match change after locking (e.g. a VLR correction), the lock is
  void: it is shown as void and never scored, rather than scored against a different match.
- A match that started before any lock was made is simply not part of the live record.
"""
from __future__ import annotations

import calendar
import json
import sqlite3
import time
from dataclasses import dataclass

from valo.predict import Predictor


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def to_be_locked(conn: sqlite3.Connection, now: str, horizon_days: float = 14.0) -> list[tuple]:
    start = calendar.timegm(time.strptime(now, "%Y-%m-%dT%H:%M:%SZ"))   # UTC, like every date here
    horizon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start + horizon_days * 86400))
    return conn.execute(
        """SELECT m.match_id, m.date, m.team_a, m.team_b, m.best_of, m.stage, e.name
           FROM tier1_matches m LEFT JOIN events e ON e.event_id = m.event_id
           WHERE m.status = 'upcoming' AND m.team_a IS NOT NULL AND m.team_b IS NOT NULL
             AND m.date IS NOT NULL AND m.date > ? AND m.date <= ?
             AND m.match_id NOT IN (SELECT match_id FROM live_predictions)
           ORDER BY m.date""", (now, horizon)).fetchall()


def lock_upcoming(conn: sqlite3.Connection, predictor: Predictor, model_version: str,
                  now: str | None = None, horizon_days: float = 14.0) -> list[int]:
    """Lock a prediction for every eligible upcoming match. Returns the match ids locked."""
    from valo.export.write_json import build_prediction
    now = now or now_iso()
    locked = []
    for mid, date, a, b, bo, stage, event in to_be_locked(conn, now, horizon_days):
        pred = build_prediction(conn, predictor, a, b, bo or 3, date, mid, event, stage)
        pred = pred.model_copy(update={"locked_at": now})
        p_elo = predictor.elo_series_prob(a, b, bo or 3)
        with conn:
            conn.execute(
                """INSERT INTO live_predictions (match_id, locked_at, model_version, match_date, team_a, team_b,
                                                 best_of, p_a_win, p_a_win_elo, prediction)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (mid, now, model_version, date, a, b, bo or 3, pred.p_a_win, p_elo, pred.model_dump_json()))
        locked.append(mid)
    return locked


@dataclass
class Settled:
    match_id: int
    prediction: dict
    model_version: str
    locked_at: str
    p_a_win: float
    p_a_win_elo: float
    a_won: int | None          # None = void (teams changed after locking)
    score: str | None          # from team A's side as locked
    winner_id: int | None


def settled(conn: sqlite3.Connection) -> list[Settled]:
    """Locked predictions whose match has finished, scored from the locked team order."""
    out = []
    for (mid, locked_at, version, la, lb, p, p_elo, blob, ma, mb, sa, sb, winner) in conn.execute(
            """SELECT l.match_id, l.locked_at, l.model_version, l.team_a, l.team_b, l.p_a_win, l.p_a_win_elo,
                      l.prediction, m.team_a, m.team_b, m.score_a, m.score_b, m.winner
               FROM live_predictions l JOIN tier1_matches m USING (match_id)
               WHERE m.status = 'completed' AND m.winner IS NOT NULL
               ORDER BY m.date DESC"""):
        same, swapped = (ma, mb) == (la, lb), (ma, mb) == (lb, la)
        if not (same or swapped):
            a_won = score = None
        else:
            a_won = int(winner == la)
            score = f"{sa}-{sb}" if same else f"{sb}-{sa}"
        out.append(Settled(mid, json.loads(blob), version, locked_at, p, p_elo, a_won, score,
                           winner if a_won is not None else None))
    return out


def pending(conn: sqlite3.Connection) -> list[dict]:
    """Locked predictions whose match is still upcoming (what the site shows as upcoming).
    Forfeits and removed matches drop out rather than sitting there forever."""
    return [json.loads(blob) for (blob,) in conn.execute(
        """SELECT l.prediction FROM live_predictions l JOIN tier1_matches m USING (match_id)
           WHERE m.status = 'upcoming' ORDER BY l.match_date""")]
