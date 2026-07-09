"""Turn per-map win probabilities into series odds."""
from __future__ import annotations

from functools import lru_cache


def series_score_distribution(map_probs: list[float], best_of: int) -> dict[tuple[int, int], float]:
    """Probability of each final score (a_maps, b_maps), maps played in order.

    map_probs[i] = P(team A wins map i). Exact, no simulation.
    """
    need = best_of // 2 + 1
    if len(map_probs) < 2 * need - 1:
        raise ValueError(f"best-of-{best_of} needs {2 * need - 1} map probabilities, got {len(map_probs)}")
    probs = tuple(map_probs)

    @lru_cache(maxsize=None)
    def go(i: int, a: int, b: int) -> tuple[tuple[tuple[int, int], float], ...]:
        if a == need or b == need:
            return (((a, b), 1.0),)
        p = probs[i]
        out: dict[tuple[int, int], float] = {}
        for score, q in go(i + 1, a + 1, b):
            out[score] = out.get(score, 0.0) + p * q
        for score, q in go(i + 1, a, b + 1):
            out[score] = out.get(score, 0.0) + (1 - p) * q
        return tuple(out.items())

    return dict(go(0, 0, 0))


def series_win_prob(map_probs: list[float], best_of: int) -> float:
    need = best_of // 2 + 1
    return sum(q for (a, _), q in series_score_distribution(map_probs, best_of).items() if a == need)
