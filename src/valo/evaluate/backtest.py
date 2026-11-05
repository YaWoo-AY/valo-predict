"""Walk-forward backtest of the Elo baseline.

Elo is an online model, so every prediction is made before the result it predicts is
used: the whole history is one walk forward. The calendar is split into:

    burn-in   2023            ratings settle; not scored
    train     2024            | tuning objective: log loss over both. Every prediction is made
    valid     2025-01 .. 06   | before its result is seen, so both are out-of-sample for Elo.
    test      2025-07 .. 2026 reported; SPENT (examined while diagnosing misses, Nov 2026)
    holdout   2027 onward     untouched; only `holdout-report` scores it, to confirm fixes

Tuning on valid alone (about 750 maps) overfit: K ran to the edge of the grid and the
test score got worse. Two periods (about 1,860 maps) give a steadier objective.

Three kinds of prediction are scored:
    map         P(A wins this map), knowing the map and who picked it (post-veto)
    series_pre  P(A wins the series) before the veto: overall strength only
    series_post P(A wins the series) after the veto: map-specific odds over the veto's map order
"""
from __future__ import annotations

import itertools
import json
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from valo.evaluate.metrics import calibration, summarise
from valo.ratings.elo import EloModel, EloParams
from valo.ratings.tier2 import Tier2History
from valo.ratings.series import series_score_distribution

SPLITS = [("burnin", "2024-01-01"), ("train", "2025-01-01"), ("valid", "2025-07-01"), ("test", "2027-01-01"),
          ("holdout", "9999")]
# The test period was examined while diagnosing misses (Nov 2026), so it is "spent": still
# reported, but no longer an unbiased score. The holdout (2027 onward) had not been played
# when the model was frozen; only `holdout-report` looks at it, to confirm or reject fixes.
SPENT = {"test"}


def split_of(date: str) -> str:
    for name, end in SPLITS:
        if date < end:
            return name
    return "holdout"


@dataclass
class MatchRow:
    match_id: int
    date: str
    team_a: int
    team_b: int
    best_of: int
    winner: int
    maps: list[dict] = field(default_factory=list)       # played maps, in order
    veto_maps: list[tuple[str, int | None]] = field(default_factory=list)  # (map, picker) picks then decider


@dataclass
class Dataset:
    matches: list[MatchRow]                     # tier 1 only
    team_region: dict[int, str | None]
    tier2: Tier2History = field(default_factory=Tier2History)   # seeds newcomers; never trained on


def load_dataset(conn: sqlite3.Connection) -> Dataset:
    conn.row_factory = sqlite3.Row
    # A team's region = the league region it plays in most (known in advance, not a leak).
    region_votes: dict[int, Counter] = defaultdict(Counter)
    for r in conn.execute("""SELECT m.team_a, m.team_b, e.region FROM tier1_matches m JOIN events e USING (event_id)
                             WHERE e.region IS NOT NULL"""):
        region_votes[r["team_a"]][r["region"]] += 1
        region_votes[r["team_b"]][r["region"]] += 1
    team_region = {t: c.most_common(1)[0][0] for t, c in region_votes.items()}

    matches: dict[int, MatchRow] = {}
    for r in conn.execute("""SELECT match_id, date, team_a, team_b, best_of, winner FROM tier1_matches
                             WHERE status = 'completed' AND winner IS NOT NULL AND date IS NOT NULL
                             ORDER BY date, match_id"""):
        matches[r["match_id"]] = MatchRow(r["match_id"], r["date"], r["team_a"], r["team_b"],
                                          r["best_of"] or 3, r["winner"])
    for r in conn.execute("SELECT * FROM maps ORDER BY match_id, map_order"):
        if r["match_id"] in matches and r["winner"] is not None:
            matches[r["match_id"]].maps.append(dict(r))
    for r in conn.execute("""SELECT match_id, map, team_id, action FROM vetoes
                             WHERE action IN ('pick', 'decider') ORDER BY match_id, step"""):
        if r["match_id"] in matches:
            matches[r["match_id"]].veto_maps.append((r["map"], r["team_id"] if r["action"] == "pick" else None))
    for t in {m.team_a for m in matches.values()} | {m.team_b for m in matches.values()}:
        team_region.setdefault(t, None)
    return Dataset([m for m in matches.values() if m.maps], team_region, Tier2History.from_db(conn))


@dataclass
class BacktestResult:
    params: EloParams
    map_preds: list[dict]
    series_preds: list[dict]
    model: EloModel

    def metrics(self, split: str) -> dict:
        out = {}
        mp = [p for p in self.map_preds if p["split"] == split]
        sp = [p for p in self.series_preds if p["split"] == split]
        out["map"] = summarise([p["p_a"] for p in mp], [p["a_won"] for p in mp])
        out["series_pre"] = summarise([p["p_pre"] for p in sp], [p["a_won"] for p in sp])
        out["series_post"] = summarise([p["p_post"] for p in sp], [p["a_won"] for p in sp])
        return out


def _veto_order(m: MatchRow) -> list[tuple[str | None, int | None]]:
    """Maps in the order they would be played: veto picks then decider; fall back to played maps."""
    need = 2 * (m.best_of // 2 + 1) - 1
    slots: list[tuple[str | None, int | None]] = list(m.veto_maps[:need])
    if len(slots) < need:
        seen = {s[0] for s in slots}
        slots += [(x["map_name"], x["picked_by"]) for x in m.maps if x["map_name"] not in seen]
    slots += [(None, None)] * (need - len(slots))   # unknown map: overall strength only
    return slots[:need]


def seed_for(data: Dataset, params: EloParams, team: int, date: str) -> float:
    """Elo seed for a team first seen at `date`, from tier 2 results before then (0 if off)."""
    if not params.t2_scale:
        return 0.0
    from valo.ratings.tier2 import _day
    return data.tier2.team_seed(team, _day(date), params.t2_scale, params.t2_window_days)


def run(data: Dataset, params: EloParams) -> BacktestResult:
    model = EloModel(params)
    map_preds, series_preds = [], []
    for m in data.matches:
        model.start_season(int(m.date[:4]))
        for t in (m.team_a, m.team_b):
            model.ensure_team(t, data.team_region.get(t), seed_for(data, params, t, m.date))
        split = split_of(m.date)
        a, b = m.team_a, m.team_b

        p_generic = model.p_map(a, b)
        need = 2 * (m.best_of // 2 + 1) - 1
        pre = series_score_distribution([p_generic] * need, m.best_of)
        post_probs = [model.p_map(a, b, name, picker) if name else p_generic for name, picker in _veto_order(m)]
        post = series_score_distribution(post_probs, m.best_of)
        win = m.best_of // 2 + 1
        series_preds.append({
            "match_id": m.match_id, "date": m.date, "team_a": a, "team_b": b, "best_of": m.best_of,
            "p_pre": sum(q for (x, _), q in pre.items() if x == win),
            "p_post": sum(q for (x, _), q in post.items() if x == win),
            "score_dist": {f"{x}-{y}": round(q, 4) for (x, y), q in sorted(post.items())},
            "a_won": int(m.winner == a), "split": split,
        })
        for mp in m.maps:
            a_won = mp["winner"] == a
            p = model.update(a, b, mp["map_name"], a_won, mp["picked_by"], mp["score_a"], mp["score_b"])
            map_preds.append({"map_id": mp["map_id"], "match_id": m.match_id, "date": m.date,
                              "team_a": a, "team_b": b, "map_name": mp["map_name"],
                              "picked_by": mp["picked_by"], "p_a": p, "a_won": int(a_won), "split": split})
    return BacktestResult(params, map_preds, series_preds, model)


GRID = {
    "k": [8, 12, 16, 20, 24, 32, 40, 48, 64],
    "k_map": [0, 4, 8, 16, 24],
    "cold_boost": [1.0, 2.0, 3.0],
    "k_region": [0, 4, 8, 16],
    "season_revert": [0.0, 0.15, 0.3, 0.5],
    "new_team_gap": [0, 50, 100, 150],
    "pick_bonus": [0, 10, 20, 30, 45],
    "margin_weight": [0.0, 0.25, 0.5, 0.75, 1.0],
    "team_cold_maps": [0, 10, 20, 40],
    "team_cold_boost": [1.0, 1.5, 2.0, 3.0],
    "t2_scale": [0.0, 0.25, 0.5, 0.75, 1.0],
}


def objective(result: BacktestResult) -> float:
    """Map log loss over train + valid. The test split is never looked at."""
    preds = [p for p in result.map_preds if p["split"] in ("train", "valid")]
    return summarise([p["p_a"] for p in preds], [p["a_won"] for p in preds])["log_loss"]


def tune(data: Dataset, start: EloParams | None = None, passes: int = 10, verbose: bool = True) -> EloParams:
    """Coordinate descent on the objective until a full pass finds no improvement."""
    best = start or EloParams()
    best_score = objective(run(data, best))
    for n in range(passes):
        improved = False
        for name, values in GRID.items():
            for v in values:
                cand = replace(best, **{name: v})
                score = objective(run(data, cand))
                if score < best_score - 1e-6:
                    best, best_score, improved = cand, score, True
        if verbose:
            print(f"  pass {n + 1}: train+valid map log loss {best_score:.4f}  {best.to_dict()}")
        if not improved:
            break
    return best


# ---- persistence ------------------------------------------------------------
def save(conn: sqlite3.Connection, result: BacktestResult, model_name: str = "elo") -> int:
    """Store predictions for the app. Holdout predictions are never stored or summarised here:
    only `holdout-report` looks at them, so they cannot leak into development."""
    result = BacktestResult(result.params, [p for p in result.map_preds if p["split"] != "holdout"],
                            [p for p in result.series_preds if p["split"] != "holdout"], result.model)
    metrics = {s: result.metrics(s) for s in ("train", "valid", "test")
               if any(p["split"] == s for p in result.series_preds)}
    test_map = [p for p in result.map_preds if p["split"] == "test"]
    metrics["test_calibration"] = calibration([p["p_a"] for p in test_map], [p["a_won"] for p in test_map])
    with conn:
        cur = conn.execute("INSERT INTO bt_runs (model, created_at, params, metrics) VALUES (?, ?, ?, ?)",
                           (model_name, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            json.dumps(result.params.to_dict()), json.dumps(metrics)))
        run_id = cur.lastrowid
        conn.execute("DELETE FROM bt_map_predictions WHERE model = ?", (model_name,))
        conn.execute("DELETE FROM bt_series_predictions WHERE model = ?", (model_name,))
        conn.executemany(
            """INSERT INTO bt_map_predictions (model, run_id, map_id, match_id, date, team_a, team_b, map_name,
                                               picked_by, p_a, a_won, split)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(model_name, run_id, p["map_id"], p["match_id"], p["date"], p["team_a"], p["team_b"], p["map_name"],
              p["picked_by"], p["p_a"], p["a_won"], p["split"]) for p in result.map_preds])
        conn.executemany(
            """INSERT INTO bt_series_predictions (model, run_id, match_id, date, team_a, team_b, best_of,
                                                  p_pre, p_post, score_dist, a_won, split)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(model_name, run_id, p["match_id"], p["date"], p["team_a"], p["team_b"], p["best_of"], p["p_pre"],
              p["p_post"], json.dumps(p["score_dist"]), p["a_won"], p["split"]) for p in result.series_preds])
        m = result.model
        conn.execute("DELETE FROM team_ratings WHERE model = ?", (model_name,))
        conn.executemany(
            "INSERT INTO team_ratings (model, team_id, rating, region_strength, maps_played) VALUES (?, ?, ?, ?, ?)",
            [(model_name, t, r, m.region_strength.get(m.team_region.get(t) or "", 0.0), m.maps_played.get(t, 0))
             for t, r in m.rating.items()])
        conn.execute("DELETE FROM team_map_ratings WHERE model = ?", (model_name,))
        conn.executemany(
            "INSERT INTO team_map_ratings (model, team_id, map_name, map_offset, games) VALUES (?, ?, ?, ?, ?)",
            [(model_name, t, mp, o, m.map_games.get((t, mp), 0)) for (t, mp), o in m.offset.items()])
        for t, region in m.team_region.items():
            if region:
                conn.execute("UPDATE teams SET region = COALESCE(region, ?) WHERE team_id = ?", (region, t))
    return run_id
