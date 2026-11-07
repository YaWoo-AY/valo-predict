"""Tier 2 (Challengers and other non-partnered) history, used only to seed newcomers.

Tier 2 matches never enter Elo, training rows, backtests or the website. They answer two
point-in-time questions about a team or player that is new to the partnered leagues:

  team_record(team, day)    recent tier 2 map wins / maps, in the window before `day`
  player_rating(player, day) recent tier 2 rating and number of maps, in the window

Only maps strictly before `day` count, so a seed never uses the future.
"""
from __future__ import annotations

import bisect
import math
import sqlite3
from collections import defaultdict
from datetime import datetime


def _day(date: str) -> float:
    return datetime.fromisoformat(date.replace("Z", "+00:00")).timestamp() / 86400.0


class Tier2History:
    def __init__(self) -> None:
        self.team_days: dict[int, list[float]] = defaultdict(list)
        self.team_wins: dict[int, list[float]] = defaultdict(list)       # cumulative wins
        self.player_days: dict[int, list[float]] = defaultdict(list)
        self.player_sum: dict[int, list[float]] = defaultdict(list)      # cumulative rating sum

    @classmethod
    def from_db(cls, conn: sqlite3.Connection) -> "Tier2History":
        h = cls()
        rows = conn.execute(
            """SELECT m.date, mp.map_id, m.team_a, m.team_b, mp.winner
               FROM maps mp JOIN matches m USING (match_id) JOIN events e ON e.event_id = m.event_id
               WHERE e.tier = 2 AND m.status = 'completed' AND m.date IS NOT NULL AND mp.winner IS NOT NULL
               ORDER BY m.date, mp.map_order""").fetchall()
        for date, _map_id, a, b, winner in rows:
            d = _day(date)
            for t in (a, b):
                if t is None:
                    continue
                prev = h.team_wins[t][-1] if h.team_wins[t] else 0.0
                h.team_days[t].append(d)
                h.team_wins[t].append(prev + float(winner == t))
        for date, player, rating in conn.execute(
                """SELECT m.date, s.player_id, s.rating
                   FROM player_map_stats s JOIN maps mp USING (map_id) JOIN matches m USING (match_id)
                   JOIN events e ON e.event_id = m.event_id
                   WHERE e.tier = 2 AND s.rating IS NOT NULL AND m.date IS NOT NULL
                   ORDER BY m.date"""):
            prev = h.player_sum[player][-1] if h.player_sum[player] else 0.0
            h.player_days[player].append(_day(date))
            h.player_sum[player].append(prev + rating)
        return h

    @staticmethod
    def _window(days: list[float], cum: list[float], day: float, window: float) -> tuple[float, int]:
        hi = bisect.bisect_left(days, day)            # strictly before `day`
        lo = bisect.bisect_left(days, day - window)
        if hi <= lo:
            return 0.0, 0
        total = cum[hi - 1] - (cum[lo - 1] if lo > 0 else 0.0)
        return total, hi - lo

    def team_record(self, team: int, day: float, window: float = 365.0) -> tuple[float, int]:
        """(map wins, maps) in tier 2 during [day - window, day)."""
        return self._window(self.team_days.get(team, []), self.team_wins.get(team, []), day, window)

    def player_rating(self, player: int, day: float, window: float = 365.0) -> tuple[float, int]:
        """(mean rating, maps) in tier 2 during [day - window, day); (1.0, 0) if none."""
        total, n = self._window(self.player_days.get(player, []), self.player_sum.get(player, []), day, window)
        return (total / n, n) if n else (1.0, 0)

    def team_seed(self, team: int, day: float, scale: float, window: float = 365.0,
                  prior_maps: float = 10.0) -> float:
        """Elo offset for a newcomer from its tier 2 record: scale x (Elo gap implied by its
        shrunk map win rate). 0 when there is no record or the scale is 0."""
        if not scale:
            return 0.0
        wins, n = self.team_record(team, day, window)
        if n == 0:
            return 0.0
        wr = (wins + 0.5 * prior_maps) / (n + prior_maps)
        return scale * 400.0 * math.log10(wr / (1.0 - wr))

    def __bool__(self) -> bool:
        return bool(self.team_days) or bool(self.player_days)
