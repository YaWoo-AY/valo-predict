"""Veto model: who bans and picks which maps, and the series odds over every possible veto.

Formats (seen in the data; check new events against the scraped veto text):
    bo3      first ban, second ban, first pick, second pick, first ban, second ban, decider
    bo5      first ban, second ban, first pick, second pick, first pick, second pick, decider
    bo5_adv  first ban, first ban, first pick, second pick, first pick, second pick, decider
             (the upper-bracket team bans twice: its two-ban advantage)

Choices: at each step a team chooses among the maps still available in the event's active
pool, with probability proportional to how often it made that choice recently (decayed),
plus a league-wide prior so new maps and new teams get sensible odds.

Pre-veto series odds average the series odds over every possible veto, weighted by its
probability, computed exactly. For bo3 and bo5 the
first-ban team is unknown before the match (seed or coin flip), so both orders are averaged;
for bo5_adv the upper-bracket team is known, so its order is used.
"""
from __future__ import annotations

import math
from collections import defaultdict
from functools import lru_cache

FORMATS: dict[str, list[tuple[str, str]]] = {
    "bo3":     [("ban", "F"), ("ban", "S"), ("pick", "F"), ("pick", "S"), ("ban", "F"), ("ban", "S"), ("decider", "-")],
    "bo5":     [("ban", "F"), ("ban", "S"), ("pick", "F"), ("pick", "S"), ("pick", "F"), ("pick", "S"), ("decider", "-")],
    "bo5_adv": [("ban", "F"), ("ban", "F"), ("pick", "F"), ("pick", "S"), ("pick", "F"), ("pick", "S"), ("decider", "-")],
}


def detect_format(best_of: int, steps: list[tuple[str, int | None]]) -> str | None:
    """steps: (action, team_id) in order. Returns a FORMATS key, or None if it matches none."""
    if not steps:
        return None
    first = steps[0][1]
    pattern = [(act, "-" if t is None else ("F" if t == first else "S")) for act, t in steps]
    for name, fmt in FORMATS.items():
        if (best_of == 3) == name.startswith("bo3") and pattern == fmt:
            return name
    return None


class VetoModel:
    def __init__(self, half_life: float = 240.0, prior_weight: float = 1.0, floor: float = 0.5):
        self.half_life, self.prior_weight, self.floor = half_life, prior_weight, floor
        self.team: dict[tuple[int, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        self.league: dict[str, dict[str, float]] = {"ban": defaultdict(float), "pick": defaultdict(float)}
        self.team_day: dict[tuple[int, str], float] = {}
        self.league_day: float | None = None

    def _decay(self, store: dict, last: float | None, day: float) -> None:
        if last is not None and day > last:
            f = 0.5 ** ((day - last) / self.half_life)
            for k in store:
                store[k] *= f

    def _team_counts(self, team: int, action: str, day: float) -> dict[str, float]:
        key = (team, action)
        self._decay(self.team[key], self.team_day.get(key), day)
        self.team_day[key] = max(day, self.team_day.get(key, day))
        return self.team[key]

    def _league_counts(self, action: str, day: float) -> dict[str, float]:
        if self.league_day is None or day > self.league_day:
            for store in self.league.values():
                self._decay(store, self.league_day, day)
            self.league_day = day
        return self.league[action]

    def choice_probs(self, team: int, action: str, remaining: list[str], day: float) -> dict[str, float]:
        tc = self._team_counts(team, action, day)
        lc = self._league_counts(action, day)
        total = sum(lc[m] for m in remaining) or 1.0
        w = {m: tc[m] + self.prior_weight * (len(remaining) * lc[m] / total + self.floor) for m in remaining}
        z = sum(w.values())
        return {m: v / z for m, v in w.items()}

    def observe(self, steps: list[tuple[str, int | None, str]], day: float) -> None:
        """Record a played veto: (action, team, map) per step. Call after predicting the match."""
        for action, team, map_name in steps:
            if action in ("ban", "pick") and team is not None:
                self._team_counts(team, action, day)[map_name] += 1.0
                self._league_counts(action, day)[map_name] += 1.0

    def step_log_likelihood(self, steps: list[tuple[str, int | None, str]], pool: list[str], day: float) -> tuple[float, float, int]:
        """Average log-probability of the actual choices, and of a uniform guess, over a veto."""
        remaining = list(pool)
        ll = uni = 0.0
        n = 0
        for action, team, map_name in steps:
            if map_name not in remaining:
                return ll, uni, n   # veto names a map outside the recorded pool: stop scoring
            if action in ("ban", "pick") and team is not None and len(remaining) > 1:
                p = self.choice_probs(team, action, remaining, day)[map_name]
                ll += math.log(max(p, 1e-9))
                uni += math.log(1.0 / len(remaining))
                n += 1
            remaining.remove(map_name)
        return ll, uni, n

    # ---- pre-veto series odds ------------------------------------------------------
    def series_prob(self, fmt: str, first: int, second: int, team_a: int, pool: list[str], day: float,
                    map_prob, best_of: int) -> float:
        """P(team_a wins the series) averaged over every possible veto, given the ban order.

        map_prob(map_name, picker_team_or_None) -> P(team_a wins that map).
        Exact: a memoised recursion over (step, maps left, maps picked so far). Different
        ban orders that leave the same maps collapse into one state, so a 7-map veto needs
        a few thousand states rather than 5,040 full orders.
        """
        steps = FORMATS[fmt]
        who = {"F": first, "S": second}
        need = 2 * (best_of // 2 + 1) - 1

        @lru_cache(maxsize=None)
        def probs(team: int, action: str, remaining: tuple[str, ...]) -> tuple[tuple[str, float], ...]:
            return tuple(self.choice_probs(team, action, list(remaining), day).items())

        @lru_cache(maxsize=None)
        def leaf(order: tuple) -> float:
            return _series_win([map_prob(m, pk) for m, pk in order[:need]], best_of)

        @lru_cache(maxsize=None)
        def go(i: int, remaining: tuple[str, ...], order: tuple) -> float:
            if len(order) >= need or i == len(steps) or not remaining:
                return leaf(order) if len(order) >= need else 0.5
            action, side = steps[i]
            if action == "decider" or len(remaining) == 1:
                return go(len(steps), (), order + ((remaining[0], None),))
            team = who[side]
            total = 0.0
            for m, p in probs(team, action, remaining):
                rest = tuple(x for x in remaining if x != m)
                total += p * go(i + 1, rest, order + ((m, team),) if action == "pick" else order)
            return total

        return go(0, tuple(sorted(pool)), ())


    def outlook(self, fmt: str, first: int, second: int, team_a: int, team_b: int, pool: list[str], day: float,
                map_prob, best_of: int) -> dict:
        """Like series_prob, but also returns the expected score distribution and, for every map,
        the chance it is picked by A, picked by B, or left as the decider.

        Returns {"p_win": float, "scores": {(a_maps, b_maps): p}, "maps": {map: {"a": p, "b": p, "decider": p}}}.
        """
        from valo.ratings.series import series_score_distribution

        steps = FORMATS[fmt]
        who = {"F": first, "S": second}
        need = 2 * (best_of // 2 + 1) - 1
        win = best_of // 2 + 1
        score_keys = [(win, k) for k in range(win)] + [(k, win) for k in reversed(range(win))]
        pool_sorted = tuple(sorted(pool))
        slot_index = {}
        for mp in pool_sorted:
            for role in ("a", "b", "decider"):
                slot_index[(mp, role)] = len(score_keys) + len(slot_index)
        size = len(score_keys) + len(slot_index)
        role_of = {team_a: "a", team_b: "b", None: "decider"}

        @lru_cache(maxsize=None)
        def probs(team, action, remaining):
            return tuple(self.choice_probs(team, action, list(remaining), day).items())

        @lru_cache(maxsize=None)
        def leaf(order: tuple) -> tuple:
            vec = [0.0] * size
            dist = series_score_distribution([map_prob(m, pk) for m, pk in order[:need]], best_of)
            for i, key in enumerate(score_keys):
                vec[i] = dist.get(key, 0.0)
            for m, pk in order[:need]:
                vec[slot_index[(m, role_of[pk])]] += 1.0
            return tuple(vec)

        @lru_cache(maxsize=None)
        def go(i: int, remaining: tuple, order: tuple) -> tuple:
            if len(order) >= need or i == len(steps) or not remaining:
                return leaf(order) if len(order) >= need else tuple([0.0] * size)
            action, side = steps[i]
            if action == "decider" or len(remaining) == 1:
                return go(len(steps), (), order + ((remaining[0], None),))
            team = who[side]
            acc = [0.0] * size
            for m, p in probs(team, action, remaining):
                rest = tuple(x for x in remaining if x != m)
                sub = go(i + 1, rest, order + ((m, team),) if action == "pick" else order)
                for j in range(size):
                    acc[j] += p * sub[j]
            return tuple(acc)

        vec = go(0, pool_sorted, ())
        scores = {key: vec[i] for i, key in enumerate(score_keys)}
        maps = {mp: {role: vec[slot_index[(mp, role)]] for role in ("a", "b", "decider")} for mp in pool_sorted}
        return {"p_win": sum(q for (x, _), q in scores.items() if x == win), "scores": scores, "maps": maps}


def average_outlooks(outlooks: list[dict]) -> dict:
    """Average several outlooks (e.g. both possible first-ban orders)."""
    n = len(outlooks)
    return {
        "p_win": sum(o["p_win"] for o in outlooks) / n,
        "scores": {k: sum(o["scores"][k] for o in outlooks) / n for k in outlooks[0]["scores"]},
        "maps": {mp: {r: sum(o["maps"][mp][r] for o in outlooks) / n for r in roles}
                 for mp, roles in outlooks[0]["maps"].items()},
    }


def _series_win(map_probs: list[float], best_of: int) -> float:
    """P(first to best_of//2+1 map wins), maps played in order. Small iterative DP."""
    need = best_of // 2 + 1
    states = {(0, 0): 1.0}
    win = 0.0
    for p in map_probs:
        nxt: dict[tuple[int, int], float] = {}
        for (a, b), q in states.items():
            for (a2, b2), w in (((a + 1, b), p), ((a, b + 1), 1 - p)):
                if a2 == need:
                    win += q * w
                elif b2 != need:
                    nxt[(a2, b2)] = nxt.get((a2, b2), 0.0) + q * w
        states = nxt
    return win
