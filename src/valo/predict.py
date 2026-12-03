"""Predict matches that have not been played: the live side of the model.

The Predictor replays the whole history once (features, Elo, veto habits), fits the map model
on every completed map, and then answers "team A vs team B" from the state after the last
completed match. Upcoming matches use each team's last known lineup.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import pandas as pd

from valo.evaluate.backtest import MatchRow, load_dataset, seed_for
from valo.evaluate.map_backtest import load_vetoes
from valo.dates import now_iso, to_day
from valo.features.build import FEATURE_GROUPS, FeatureBuilder, FeatureConfig, load_side_tables
from valo.models.map_model import MapModel
from valo.models.veto import VetoModel, average_outlooks
from valo.ratings.elo import EloParams

# How each feature reads as a reason, from the side of the team it favours.
REASON_LABELS = {
    "elo_diff": "stronger team rating",
    "player_rating_diff": "higher-rated players",
    "experience_diff": "more VCT experience",
    "rest_diff": "sharper match rhythm",
    "region_diff": "stronger region",
    "continuity_diff": "more settled roster",
    "standin_diff": "fewer stand-ins",
    "map_wr_diff": "better record on these maps",
    "map_exp_diff": "more experience on these maps",
    "pistol_diff": "better pistol rounds",
    "attack_diff": "stronger attack",
    "defence_diff": "stronger defence",
}


@dataclass
class TeamRef:
    team_id: int
    name: str
    tag: str | None
    region: str | None


class Predictor:
    def __init__(self, conn: sqlite3.Connection, elo_params: EloParams, groups: list[str], C: float = 0.03,
                 feature_cfg: FeatureConfig | None = None, exclude: list[str] | None = None):
        self.conn = conn
        self.features = [f for g in groups for f in FEATURE_GROUPS[g] if f not in (exclude or [])]
        data = load_dataset(conn)
        lineups, rounds, ratings = load_side_tables(conn)
        self.builder = FeatureBuilder(data, elo_params, feature_cfg, lineups, rounds, ratings)
        # Month-end Elo rating per team, recorded during the walk (for the site's rating charts).
        self.month_end_ratings: dict[int, dict[str, float]] = {}

        def record(st, m):
            for t in (m.team_a, m.team_b):
                self.month_end_ratings.setdefault(t, {})[m.date[:7]] = st.elo.rating[t]

        rows = pd.DataFrame(self.builder.walk(after_match=record))
        self.state = self.builder.state
        self.model = MapModel(self.features, "lr", C).fit(rows)
        self.data_cutoff = data.matches[-1].date if data.matches else None
        self.team_region = data.team_region

        # Veto habits from every recorded veto, in date order.
        vetoes, _ = load_vetoes(conn)
        self.veto = VetoModel()
        dates = dict(conn.execute("SELECT match_id, date FROM tier1_matches"))   # tier 2 vetoes are skipped
        latest_pool, latest_date = None, ""
        for mid in sorted(vetoes, key=lambda m: dates.get(m) or ""):
            info, date = vetoes[mid], dates.get(mid)
            if not date:
                continue
            self.veto.observe(info.steps, to_day(date))
            if len(info.pool) == 7 and date >= latest_date:
                latest_pool, latest_date = info.pool, date
        self.current_pool = latest_pool or []

    # ---- team lookup ---------------------------------------------------------------
    def team(self, query: str | int) -> TeamRef:
        if isinstance(query, int) or str(query).isdigit():
            row = self.conn.execute("SELECT team_id, name, tag, region FROM teams WHERE team_id = ?",
                                    (int(query),)).fetchone()
        else:
            q = str(query).strip().lower()
            row = self.conn.execute(
                """SELECT t.team_id, t.name, t.tag, t.region FROM teams t
                   LEFT JOIN team_aliases a ON a.team_id = t.team_id
                   WHERE lower(t.name) = ? OR lower(t.tag) = ? OR lower(a.alias) = ?
                   ORDER BY (SELECT MAX(date) FROM tier1_matches m WHERE t.team_id IN (m.team_a, m.team_b)) DESC
                   LIMIT 1""", (q, q, q)).fetchone()
        if row is None:
            raise KeyError(f"unknown team: {query!r}")
        return TeamRef(*row)

    # ---- one match -------------------------------------------------------------------
    def predict(self, team_a: str | int, team_b: str | int, best_of: int = 3, date: str | None = None,
                pool: list[str] | None = None, fmt: str | None = None, first_ban: str | int | None = None) -> dict:
        a, b = self.team(team_a), self.team(team_b)
        date = date or now_iso()
        day = to_day(date)
        st = self.state
        st.elo.start_season(int(date[:4]))
        for t in (a, b):
            st.elo.ensure_team(t.team_id, self.team_region.get(t.team_id) or t.region,
                               seed_for(self.builder.data, self.builder.elo_params, t.team_id, date))
        m = MatchRow(-1, date, a.team_id, b.team_id, best_of, winner=-1)
        pool = sorted(pool or self.current_pool)
        fmt = fmt or ("bo3" if best_of == 3 else "bo5")

        grid = [(mp, pk) for mp in pool for pk in (a.team_id, b.team_id, None)]
        frame = pd.DataFrame([self.builder.row(st, m, day, a.team_id, b.team_id, mp, pk, None) for mp, pk in grid])
        probs = dict(zip(grid, self.model.predict(frame)))

        def mp_fn(name, picker):
            return probs[(name, picker)]

        if fmt == "bo5_adv" and first_ban is not None:
            f = self.team(first_ban).team_id
            orders = [(f, b.team_id if f == a.team_id else a.team_id)]
        else:
            orders = [(a.team_id, b.team_id), (b.team_id, a.team_id)]
        out = average_outlooks([self.veto.outlook(fmt, f, s, a.team_id, b.team_id, pool, day, mp_fn, best_of)
                                for f, s in orders])

        generic = pd.DataFrame([self.builder.row(st, m, day, a.team_id, b.team_id, None, None, None)])
        return {
            "team_a": a, "team_b": b, "best_of": best_of, "format": fmt, "date": date, "pool": pool,
            "p_win": out["p_win"],
            "scores": out["scores"],
            "maps": {mp: {"p_selected": sum(r.values()), "picked_by_a": r["a"], "picked_by_b": r["b"],
                          "decider": r["decider"],
                          "p_a_if_a_picks": probs[(mp, a.team_id)], "p_a_if_b_picks": probs[(mp, b.team_id)],
                          "p_a_if_decider": probs[(mp, None)]} for mp, r in out["maps"].items()},
            "reasons": self.reasons(generic, a, b),
        }

    def elo_series_prob(self, team_a: int, team_b: int, best_of: int) -> float:
        """The Elo baseline's pre-veto series odds from the current state (call after predict())."""
        from valo.ratings.series import series_win_prob
        p = self.state.elo.p_map(team_a, team_b)
        return series_win_prob([p] * (2 * (best_of // 2 + 1) - 1), best_of)

    def reasons(self, row: pd.DataFrame, a: TeamRef, b: TeamRef, top: int = 3) -> list[dict]:
        """The largest contributions to the log-odds, phrased from the favoured team's side."""
        coefs = self.model.coefficients()
        x = self.model.scaler.transform(row[self.features].to_numpy(float))[0]
        contrib = {f: coefs[f] * v for f, v in zip(self.features, x) if f in REASON_LABELS}
        ranked = sorted(contrib.items(), key=lambda kv: -abs(kv[1]))[:top]
        return [{"team": (a if c > 0 else b).name, "factor": REASON_LABELS[f], "feature": f,
                 "log_odds": round(abs(c), 3)} for f, c in ranked if abs(c) > 1e-6]
