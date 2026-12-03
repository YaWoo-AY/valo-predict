"""Queries behind the internal Streamlit app. Kept here so they can be tested without Streamlit."""
from __future__ import annotations

import json
import sqlite3

import pandas as pd

from valo.dates import days_ago
from valo.evaluate.metrics import COIN_FLIP, calibration, log_loss_one


def latest_run(conn: sqlite3.Connection, model: str = "elo") -> dict | None:
    row = conn.execute("SELECT run_id, created_at, params, metrics FROM bt_runs WHERE model = ? "
                       "ORDER BY run_id DESC LIMIT 1", (model,)).fetchone()
    if row is None:
        return None
    return {"run_id": row[0], "created_at": row[1], "params": json.loads(row[2]), "metrics": json.loads(row[3])}


def metrics_table(run: dict) -> pd.DataFrame:
    rows = []
    for split in ("train", "valid", "test"):
        for kind, m in run["metrics"].get(split, {}).items():
            rows.append({"split": split, "prediction": kind, **m})
    df = pd.DataFrame(rows)
    df["vs coin flip"] = df["log_loss"] - COIN_FLIP
    return df


def series_table(conn: sqlite3.Connection, split: str | None = None, team: str | None = None,
                 model: str = "elo") -> pd.DataFrame:
    df = pd.read_sql_query(
        """SELECT s.match_id, s.date, ta.name AS team_a, tb.name AS team_b, s.best_of,
                  s.p_pre, s.p_post, s.a_won, s.split, e.name AS event,
                  COALESCE(e.region, 'international') AS region, m.score_a, m.score_b
           FROM bt_series_predictions s
           JOIN matches m USING (match_id)
           JOIN teams ta ON ta.team_id = s.team_a
           JOIN teams tb ON tb.team_id = s.team_b
           LEFT JOIN events e ON e.event_id = m.event_id
           WHERE s.model = ?
           ORDER BY s.date DESC""", conn, params=(model,))
    if split:
        df = df[df["split"] == split]
    if team:
        df = df[(df["team_a"] == team) | (df["team_b"] == team)]
    df = df.copy()
    df["favourite"] = df.apply(lambda r: r.team_a if r.p_pre >= 0.5 else r.team_b, axis=1)
    df["fav_prob"] = df["p_pre"].where(df["p_pre"] >= 0.5, 1 - df["p_pre"])
    df["winner"] = df.apply(lambda r: r.team_a if r.a_won else r.team_b, axis=1)
    df["correct"] = df["favourite"] == df["winner"]
    df["log_loss"] = [log_loss_one(p, y) for p, y in zip(df["p_pre"], df["a_won"])]
    # Score from the winner's side, e.g. "2-1", so it reads naturally next to the winner column.
    df["score"] = [f"{max(x, y)}-{min(x, y)}" if pd.notna(x) and pd.notna(y) else ""
                   for x, y in zip(df["score_a"], df["score_b"])]
    return df


def match_maps(conn: sqlite3.Connection, match_id: int, model: str = "elo") -> pd.DataFrame:
    return pd.read_sql_query(
        """SELECT p.map_name AS map, mp.map_order AS "order", tp.name AS picked_by,
                  p.p_a, p.a_won, mp.score_a, mp.score_b
           FROM bt_map_predictions p
           JOIN maps mp USING (map_id)
           LEFT JOIN teams tp ON tp.team_id = p.picked_by
           WHERE p.model = ? AND p.match_id = ?
           ORDER BY mp.map_order""", conn, params=(model, match_id))


def score_distribution(conn: sqlite3.Connection, match_id: int, model: str = "elo") -> dict[str, float]:
    row = conn.execute("SELECT score_dist FROM bt_series_predictions WHERE model = ? AND match_id = ?",
                       (model, match_id)).fetchone()
    return json.loads(row[0]) if row else {}


def calibration_df(conn: sqlite3.Connection, kind: str = "map", split: str = "test",
                   model: str = "elo", bins: int = 10) -> pd.DataFrame:
    if kind == "map":
        rows = conn.execute("SELECT p_a, a_won FROM bt_map_predictions WHERE model = ? AND split = ?",
                            (model, split)).fetchall()
    else:
        rows = conn.execute("SELECT p_pre, a_won FROM bt_series_predictions WHERE model = ? AND split = ?",
                            (model, split)).fetchall()
    # Score each prediction from the favourite's side, so buckets run from 50% to 100%.
    probs = [p if p >= 0.5 else 1 - p for p, _ in rows]
    outcomes = [int(y) if p >= 0.5 else 1 - int(y) for p, y in rows]
    df = pd.DataFrame(calibration(probs, outcomes, bins))
    return df[df["n"] > 0] if not df.empty else df


def biggest_misses(conn: sqlite3.Connection, n: int = 25, split: str = "test", model: str = "elo") -> pd.DataFrame:
    df = series_table(conn, split=split, model=model)
    return df[~df["correct"]].sort_values("fav_prob", ascending=False).head(n)


def ratings_df(conn: sqlite3.Connection, region: str | None = None, active_since: str | None = None,
               model: str = "elo") -> pd.DataFrame:
    """Current ratings of teams that played since `active_since` (default: the last 12 months)."""
    active_since = active_since or days_ago(365)
    df = pd.read_sql_query(
        """SELECT t.name AS team, COALESCE(t.region, '?') AS region,
                  ROUND(r.rating + r.region_strength) AS rating, r.maps_played,
                  (SELECT MAX(date) FROM tier1_matches m WHERE m.team_a = t.team_id OR m.team_b = t.team_id) AS last_played
           FROM team_ratings r JOIN teams t USING (team_id)
           WHERE r.model = ?
           ORDER BY rating DESC""", conn, params=(model,))
    df = df[df["last_played"] >= active_since]
    if region:
        df = df[df["region"] == region]
    return df.reset_index(drop=True)


def team_names(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT t.name FROM teams t JOIN tier1_matches m ON t.team_id IN (m.team_a, m.team_b) ORDER BY t.name")]


def available_models(conn: sqlite3.Connection) -> list[str]:
    """Models with a saved backtest, newest-first preference: map_lr before elo."""
    found = [r[0] for r in conn.execute("SELECT DISTINCT model FROM bt_runs")]
    order = ["map_lr", "elo"]
    return [m for m in order if m in found] + [m for m in found if m not in order]


def splits(conn: sqlite3.Connection, model: str) -> list[str]:
    have = {r[0] for r in conn.execute("SELECT DISTINCT split FROM bt_series_predictions WHERE model = ?", (model,))}
    return [s for s in ("test", "valid", "train", "burnin") if s in have]
