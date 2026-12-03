"""Point-in-time features for the map model.

The builder walks every match in date order. For each map it first writes a feature row
from the state *before* that map, then updates the state with the result. So a row can
only ever see the past. Features are antisymmetric (team A minus team B, or a signed
indicator): swapping A and B flips every feature's sign, which lets the model be trained
symmetrically and guarantees P(A) + P(B) = 1.

Stats decay with a half-life, so recent form counts more, and are shrunk toward a prior
so a team with three maps on Abyss doesn't get an extreme win rate.

The lineup used for a match is the five players who actually played it. Lineups are
announced before a match, so this is information a predictor has at match time.
"""
from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field

from valo.dates import to_day
from valo.evaluate.backtest import Dataset, MatchRow, load_dataset, seed_for, split_of
from valo.ratings.elo import EloModel, EloParams, expected

FEATURE_GROUPS: dict[str, list[str]] = {
    "strength": ["elo_diff", "region_diff"],
    "pick_side": ["pick", "side_bias"],   # the non-picker chooses the side, so "chose side" = -pick
    "map_pool": ["map_wr_diff", "map_exp_diff"],
    "rounds": ["pistol_diff", "attack_diff", "defence_diff"],
    "players": ["player_rating_diff", "continuity_diff", "standin_diff"],
    "context": ["experience_diff", "rest_diff"],
}
FEATURES = [f for group in FEATURE_GROUPS.values() for f in group]
# The groups the map model uses unless config/map_model.json says otherwise (chosen on validation).
DEFAULT_GROUPS = ["strength", "pick_side", "players", "context"]



@dataclass
class Decayed:
    """A decaying (successes, trials) counter."""
    hits: float = 0.0
    n: float = 0.0
    day: float | None = None

    def _age(self, day: float, half_life: float) -> None:
        if self.day is not None and day > self.day:
            f = 0.5 ** ((day - self.day) / half_life)
            self.hits *= f
            self.n *= f
        self.day = day if self.day is None else max(self.day, day)

    def add(self, hits: float, n: float, day: float, half_life: float) -> None:
        self._age(day, half_life)
        self.hits += hits
        self.n += n

    def rate(self, day: float, half_life: float, prior: float, strength: float) -> float:
        self._age(day, half_life)
        return (self.hits + prior * strength) / (self.n + strength)

    def count(self, day: float, half_life: float) -> float:
        self._age(day, half_life)
        return self.n


@dataclass
class FeatureConfig:
    half_life: float = 180.0          # days
    map_prior_strength: float = 5.0   # pseudo-maps pulling a map win rate toward the team's overall rate
    round_prior_strength: float = 40.0
    player_prior_strength: float = 8.0
    k_region: float = 8.0             # region-strength step on cross-region maps
    experience_cap: float | None = None  # count at most this many maps of experience (None = no cap)
    t2_player_discount: float = 0.0   # 0 = off; else a new player's rating shrinks toward
                                      # 1 + discount x (tier 2 rating - 1) instead of toward 1.0
    t2_window_days: float = 365.0


@dataclass
class State:
    cfg: FeatureConfig
    elo: EloModel
    region: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    team_all: dict = field(default_factory=lambda: defaultdict(Decayed))
    team_map: dict = field(default_factory=lambda: defaultdict(Decayed))
    pistol: dict = field(default_factory=lambda: defaultdict(Decayed))
    attack: dict = field(default_factory=lambda: defaultdict(Decayed))
    defence: dict = field(default_factory=lambda: defaultdict(Decayed))
    map_attack: dict = field(default_factory=lambda: defaultdict(Decayed))
    player: dict = field(default_factory=lambda: defaultdict(Decayed))         # rating sum / maps
    team_player: dict = field(default_factory=lambda: defaultdict(Decayed))    # (team, player) maps
    last_lineup: dict = field(default_factory=dict)
    last_day: dict = field(default_factory=dict)
    total_maps: dict = field(default_factory=lambda: defaultdict(int))


class FeatureBuilder:
    def __init__(self, data: Dataset, elo_params: EloParams, cfg: FeatureConfig | None = None,
                 lineups: dict | None = None, rounds: dict | None = None, player_ratings: dict | None = None):
        self.data = data
        self.cfg = cfg or FeatureConfig()
        # Elo supplies overall strength only: its own pick bonus and region term are off,
        # because the map model learns those from separate features.
        self.elo_params = EloParams(**{**elo_params.to_dict(), "pick_bonus": 0.0, "k_region": 0.0})
        self.lineups = lineups or {}             # (map_id, team) -> [player ids]
        self.rounds = rounds or {}               # map_id -> [(round_no, winner, winning_side)]
        self.player_ratings = player_ratings or {}  # (map_id, player) -> rating

    # ---- one feature row ------------------------------------------------------
    def row(self, st: State, m: MatchRow, day: float, a: int, b: int, map_name: str | None,
            picker: int | None, start_side_a: str | None) -> dict[str, float]:
        c, hl = self.cfg, self.cfg.half_life
        ra, rb = self.data.team_region.get(a), self.data.team_region.get(b)
        f: dict[str, float] = {}
        f["elo_diff"] = st.elo.diff(a, b) / 100.0
        f["region_diff"] = (st.region[ra] - st.region[rb]) / 100.0 if ra and rb else 0.0

        f["pick"] = 1.0 if picker == a else -1.0 if picker == b else 0.0
        if map_name and start_side_a in ("attack", "defence"):
            bias = st.map_attack[map_name].rate(day, hl * 2, 0.5, c.round_prior_strength) - 0.5
            f["side_bias"] = (1.0 if start_side_a == "attack" else -1.0) * bias * 10
        else:
            f["side_bias"] = 0.0

        def team_map_wr(t: int) -> float:
            overall = st.team_all[t].rate(day, hl, 0.5, c.map_prior_strength)
            if not map_name:
                return 0.0
            return st.team_map[(t, map_name)].rate(day, hl, overall, c.map_prior_strength) - overall

        f["map_wr_diff"] = team_map_wr(a) - team_map_wr(b)
        f["map_exp_diff"] = (math.log1p(st.team_map[(a, map_name)].count(day, hl)) -
                             math.log1p(st.team_map[(b, map_name)].count(day, hl))) if map_name else 0.0

        def rr(store, t):
            return store[t].rate(day, hl, 0.5, c.round_prior_strength)
        f["pistol_diff"] = rr(st.pistol, a) - rr(st.pistol, b)
        f["attack_diff"] = rr(st.attack, a) - rr(st.attack, b)
        f["defence_diff"] = rr(st.defence, a) - rr(st.defence, b)

        def lineup_strength(t: int) -> tuple[float, float, float]:
            # Upcoming matches have no maps yet: use the team's last known lineup.
            players = self._lineup(m, t) or sorted(st.last_lineup.get(t, set()))
            if not players:
                return 1.0, 0.0, 0.0
            ratings = [st.player[p].rate(day, hl, self._player_prior(p, day), c.player_prior_strength)
                       for p in players]
            prev = st.last_lineup.get(t, set())
            continuity = len(prev & set(players)) if prev else 5.0
            standins = sum(1 for p in players if st.team_player[(t, p)].count(day, 90.0) < 3)
            return sum(ratings) / len(ratings), continuity, standins

        la, lb = lineup_strength(a), lineup_strength(b)
        f["player_rating_diff"] = (la[0] - lb[0]) * 10
        f["continuity_diff"] = (la[1] - lb[1]) / 5.0
        f["standin_diff"] = (la[2] - lb[2]) / 5.0

        cap = c.experience_cap if c.experience_cap is not None else float("inf")
        f["experience_diff"] = math.log1p(min(st.total_maps[a], cap)) - math.log1p(min(st.total_maps[b], cap))
        def rest(t: int) -> float:
            last = st.last_day.get(t)
            return math.log1p(min(day - last, 60.0)) if last is not None else math.log1p(60.0)
        f["rest_diff"] = rest(a) - rest(b)
        return f

    def _player_prior(self, player: int, day: float) -> float:
        """Shrinkage target for a player's rating: 1.0 (league average), or, with tier 2 seeding
        on, their discounted tier 2 rating. Tier 1 maps take over as they accumulate."""
        c = self.cfg
        if not c.t2_player_discount:
            return 1.0
        r, n = self.data.tier2.player_rating(player, day, c.t2_window_days)
        return 1.0 + c.t2_player_discount * (r - 1.0) if n else 1.0

    def _lineup(self, m: MatchRow, team: int) -> list[int]:
        for mp in m.maps:
            players = self.lineups.get((mp["map_id"], team))
            if players:
                return players
        return []

    # ---- state update ------------------------------------------------------------
    def update(self, st: State, m: MatchRow, day: float, mp: dict) -> None:
        c, hl = self.cfg, self.cfg.half_life
        a, b = m.team_a, m.team_b
        a_won = mp["winner"] == a
        st.elo.update(a, b, mp["map_name"], a_won, None, mp["score_a"], mp["score_b"])
        ra, rb = self.data.team_region.get(a), self.data.team_region.get(b)
        if ra and rb and ra != rb:
            delta = (1.0 if a_won else 0.0) - expected(st.elo.diff(a, b) + (st.region[ra] - st.region[rb]))
            st.region[ra] += c.k_region * delta
            st.region[rb] -= c.k_region * delta

        for t, won in ((a, a_won), (b, not a_won)):
            st.team_all[t].add(float(won), 1.0, day, hl)
            st.team_map[(t, mp["map_name"])].add(float(won), 1.0, day, hl)
            st.total_maps[t] += 1
            st.last_day[t] = day

        for rnd_no, winner, side in self.rounds.get(mp["map_id"], []):
            if side not in ("attack", "defence") or winner not in (a, b):
                continue
            loser = b if winner == a else a
            attacker = winner if side == "attack" else loser
            defender = loser if attacker == winner else winner
            st.attack[attacker].add(float(winner == attacker), 1.0, day, hl)
            st.defence[defender].add(float(winner == defender), 1.0, day, hl)
            st.map_attack[mp["map_name"]].add(float(side == "attack"), 1.0, day, hl * 2)
            if rnd_no in (1, 13):
                st.pistol[winner].add(1.0, 1.0, day, hl)
                st.pistol[loser].add(0.0, 1.0, day, hl)

        for t in (a, b):
            players = self.lineups.get((mp["map_id"], t), [])
            for p in players:
                r = self.player_ratings.get((mp["map_id"], p))
                if r is not None and mp.get("stats_complete", 1):
                    st.player[p].add(r, 1.0, day, hl)
                st.team_player[(t, p)].add(1.0, 1.0, day, 90.0)
            if players:
                st.last_lineup[t] = set(players)

    # ---- full walk -----------------------------------------------------------------
    def walk(self, on_match=None, after_match=None) -> list[dict]:
        """Rows for every played map, in date order. on_match(state, match, day) is called
        before each match's first map (the pre-veto moment), e.g. for series simulation;
        after_match(state, match) after its last map, e.g. to record ratings."""
        st = State(self.cfg, EloModel(self.elo_params))
        rows = []
        for m in self.data.matches:
            day = to_day(m.date)
            st.elo.start_season(int(m.date[:4]))
            for t in (m.team_a, m.team_b):
                st.elo.ensure_team(t, self.data.team_region.get(t), seed_for(self.data, self.elo_params, t, m.date))
            if on_match is not None:
                on_match(st, m, day)
            for mp in m.maps:
                f = self.row(st, m, day, m.team_a, m.team_b, mp["map_name"], mp["picked_by"], mp["starting_side_a"])
                rows.append({"map_id": mp["map_id"], "match_id": m.match_id, "date": m.date,
                             "split": split_of(m.date), "team_a": m.team_a, "team_b": m.team_b,
                             "map_name": mp["map_name"], "picked_by": mp["picked_by"],
                             "y": int(mp["winner"] == m.team_a), **f})
                self.update(st, m, day, mp)
            if after_match is not None:
                after_match(st, m)
        self.state = st    # final state, for predicting matches after the last one
        return rows


def load_side_tables(conn: sqlite3.Connection) -> tuple[dict, dict, dict]:
    lineups: dict = defaultdict(list)
    ratings: dict = {}
    for map_id, player, team, rating in conn.execute(
            "SELECT map_id, player_id, team_id, rating FROM player_map_stats"):
        lineups[(map_id, team)].append(player)
        if rating is not None:
            ratings[(map_id, player)] = rating
    rounds: dict = defaultdict(list)
    for map_id, rnd, winner, side in conn.execute(
            "SELECT map_id, round_no, winner, winning_side FROM rounds ORDER BY map_id, round_no"):
        rounds[map_id].append((rnd, winner, side))
    return dict(lineups), dict(rounds), ratings


def build(conn: sqlite3.Connection, elo_params: EloParams, cfg: FeatureConfig | None = None):
    data = load_dataset(conn)
    lineups, rounds, ratings = load_side_tables(conn)
    builder = FeatureBuilder(data, elo_params, cfg, lineups, rounds, ratings)
    return builder, builder.walk()
