"""Map-level Elo: a team rating, a per-map offset for each team, and a region term.

Win expectation for team A on a map:
    diff = (R_a + O_a[map] + G_a) - (R_b + O_b[map] + G_b) + pick_bonus * (+1 if A picked, -1 if B picked)
    E_a  = 1 / (1 + 10 ** (-diff / 400))

- R:  overall team rating, updated after every map.
- O:  map offset. Starts at 0 (cold-start prior: "as good as overall") and moves faster
      for a team's first few maps on that map, then settles to k_map.
- G:  region strength, updated only by cross-region maps. International results thereby
      shift every team of a region, not just the teams that travelled.
- New-season reversion pulls R and O partway back to the mean each calendar year.
- A team first seen after the opening season (e.g. a promoted team) starts below
  its region's average by new_team_gap, and its rating moves faster for its first
  team_cold_maps maps (team_cold_boost x k) so it finds its level quickly.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

BASE = 1500.0


@dataclass(frozen=True)
class EloParams:
    k: float = 32.0                # overall rating step
    k_map: float = 16.0            # map offset step once settled
    cold_maps: int = 5             # a team's first N maps on a map use the boosted step
    cold_boost: float = 2.0        # multiplier on k_map during cold start
    k_region: float = 8.0          # region step on cross-region maps (0 = off)
    season_revert: float = 0.25    # share of distance to the mean removed each new year
    new_team_gap: float = 50.0     # promoted / new team starts this far below its region average
    pick_bonus: float = 0.0        # Elo points for the team that picked the map (post-veto only)
    margin_weight: float = 0.0     # 0 = update on win/loss only; 1 = on round share (13-3 counts more than 14-12)
    team_cold_maps: int = 0        # a team's first N maps use a boosted step, so new teams find their level fast
    team_cold_boost: float = 1.0   # multiplier on k during a team's cold start (1 = off)
    t2_scale: float = 0.0          # newcomer seed: share of the Elo gap implied by its tier 2 record (0 = off)
    t2_window_days: float = 365.0  # tier 2 results counted for a seed: this many days before the first match

    def to_dict(self) -> dict:
        return asdict(self)


def expected(diff: float) -> float:
    return 1.0 / (1.0 + 10.0 ** (-diff / 400.0))


@dataclass
class EloModel:
    params: EloParams = field(default_factory=EloParams)
    rating: dict[int, float] = field(default_factory=dict)
    offset: dict[tuple[int, str], float] = field(default_factory=dict)
    map_games: dict[tuple[int, str], int] = field(default_factory=dict)
    region_strength: dict[str, float] = field(default_factory=dict)
    team_region: dict[int, str | None] = field(default_factory=dict)
    maps_played: dict[int, int] = field(default_factory=dict)
    season: int | None = None
    opening_season: int | None = None

    # ---- bookkeeping ------------------------------------------------------
    def start_season(self, year: int) -> None:
        if self.season is None:
            self.season = self.opening_season = year
            return
        if year <= self.season:
            return
        keep = 1.0 - self.params.season_revert
        for t in self.rating:
            self.rating[t] = BASE + (self.rating[t] - BASE) * keep
        for key in self.offset:
            self.offset[key] *= keep
        self.season = year

    def ensure_team(self, team: int, region: str | None, seed: float = 0.0) -> None:
        """Add a team the first time it plays. `seed` (Elo points, from its tier 2 record) shifts
        the starting rating of a newcomer; it is ignored in the opening season."""
        if team in self.rating:
            return
        self.team_region[team] = region
        start = BASE
        if self.season is not None and self.season != self.opening_season:
            peers = [r for t, r in self.rating.items() if self.team_region.get(t) == region]
            start = (sum(peers) / len(peers) if peers else BASE) - self.params.new_team_gap + seed
        self.rating[team] = start
        self.maps_played[team] = 0

    # ---- prediction ----------------------------------------------------------
    def _strength(self, team: int, map_name: str | None) -> float:
        s = self.rating[team] + self.region_strength.get(self.team_region.get(team) or "", 0.0)
        if map_name is not None:
            s += self.offset.get((team, map_name), 0.0)
        return s

    def diff(self, a: int, b: int, map_name: str | None = None, picker: int | None = None) -> float:
        d = self._strength(a, map_name) - self._strength(b, map_name)
        if picker == a:
            d += self.params.pick_bonus
        elif picker == b:
            d -= self.params.pick_bonus
        return d

    def p_map(self, a: int, b: int, map_name: str | None = None, picker: int | None = None) -> float:
        return expected(self.diff(a, b, map_name, picker))

    # ---- update --------------------------------------------------------------
    def update(self, a: int, b: int, map_name: str, a_won: bool, picker: int | None = None,
               rounds_a: int | None = None, rounds_b: int | None = None) -> float:
        """Record one map result. Returns the pre-map prediction for A."""
        p = self.p_map(a, b, map_name, picker)
        outcome = 1.0 if a_won else 0.0
        if self.params.margin_weight and rounds_a is not None and rounds_b is not None and rounds_a + rounds_b:
            share = rounds_a / (rounds_a + rounds_b)
            outcome = (1 - self.params.margin_weight) * outcome + self.params.margin_weight * share
        delta = outcome - p
        prm = self.params
        def step(team: int) -> float:
            cold = self.maps_played.get(team, 0) < prm.team_cold_maps
            return prm.k * (prm.team_cold_boost if cold else 1.0)
        self.rating[a] += step(a) * delta
        self.rating[b] -= step(b) * delta
        for team, sign in ((a, 1.0), (b, -1.0)):
            key = (team, map_name)
            n = self.map_games.get(key, 0)
            step = prm.k_map * (prm.cold_boost if n < prm.cold_maps else 1.0)
            self.offset[key] = self.offset.get(key, 0.0) + sign * step * delta
            self.map_games[key] = n + 1
            self.maps_played[team] = self.maps_played.get(team, 0) + 1
        ra, rb = self.team_region.get(a), self.team_region.get(b)
        if prm.k_region and ra and rb and ra != rb:
            self.region_strength[ra] = self.region_strength.get(ra, 0.0) + prm.k_region * delta
            self.region_strength[rb] = self.region_strength.get(rb, 0.0) - prm.k_region * delta
        return p


def log_loss_term(p: float, outcome: int) -> float:
    p = min(max(p, 1e-9), 1 - 1e-9)
    return -math.log(p if outcome else 1 - p)
