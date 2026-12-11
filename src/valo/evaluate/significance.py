"""How sure is the model's gain over Elo? Paired differences with an event-level block bootstrap.

The gain on one series = model log loss - Elo log loss on that series (negative = the model did
better). Series in the same event share teams, patch and format, so they are not independent;
the bootstrap therefore resamples whole events, not single series, which gives honest (wider)
intervals than a plain standard error.
"""
from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass

import numpy as np

from valo.evaluate.metrics import log_loss_array

N_BOOT = 10_000
SEED = 2027


@dataclass
class Gain:
    period: str
    n_series: int
    n_events: int
    gain: float                # mean model - Elo log loss per series (negative = model better)
    paired_se: float           # plain standard error, treating series as independent
    ci_low: float              # event-bootstrap 95% interval
    ci_high: float
    share_below_zero: float    # share of bootstrap draws in which the model beats Elo
    series_for_2se: int | None # series needed at this effect size for the gain to reach 2 standard errors

    @property
    def interval_excludes_zero(self) -> bool:
        return self.ci_high < 0 or self.ci_low > 0


def block_bootstrap(d: np.ndarray, groups: np.ndarray, n_boot: int = N_BOOT, seed: int = SEED) -> np.ndarray:
    """Bootstrap means of `d`, resampling whole groups with replacement (each draw keeps every
    series of a chosen group). Returns `n_boot` means."""
    keys, idx = np.unique(groups, return_inverse=True)
    sums = np.bincount(idx, weights=d, minlength=len(keys))
    counts = np.bincount(idx, minlength=len(keys)).astype(float)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(keys), size=(n_boot, len(keys)))
    return sums[draws].sum(axis=1) / counts[draws].sum(axis=1)


def summarise_gain(period: str, d: np.ndarray, groups: np.ndarray, n_boot: int = N_BOOT) -> Gain | None:
    if len(d) == 0:
        return None
    mean = float(d.mean())
    sd = float(d.std(ddof=1)) if len(d) > 1 else 0.0
    se = sd / math.sqrt(len(d)) if len(d) > 1 else float("nan")
    n_groups = len(np.unique(groups))
    if n_groups > 1:
        boots = block_bootstrap(d, groups, n_boot)
        lo, hi = (float(x) for x in np.percentile(boots, [2.5, 97.5]))
        below = float((boots < 0).mean())
    else:
        lo = hi = below = float("nan")
    needed = math.ceil((2 * sd / abs(mean)) ** 2) if mean and sd else None
    return Gain(period, len(d), n_groups, mean, se, lo, hi, below, needed)


def backtest_gains(conn: sqlite3.Connection, model: str = "map_lr", periods=("valid", "test"),
                   n_boot: int = N_BOOT) -> list[Gain]:
    """The series gain over Elo for each backtest period, from the stored backtests."""
    out = []
    for period in periods:
        rows = conn.execute(
            """SELECT m.p_pre, e.p_pre, m.a_won, x.event_id
               FROM bt_series_predictions m
               JOIN bt_series_predictions e ON e.match_id = m.match_id AND e.model = 'elo'
               JOIN matches x ON x.match_id = m.match_id
               WHERE m.model = ? AND m.split = ?""", (model, period)).fetchall()
        if not rows:
            continue
        p_model, p_elo, y, events = (np.array(c) for c in zip(*rows))
        d = log_loss_array(p_model, y) - log_loss_array(p_elo, y)
        g = summarise_gain(period, d, events, n_boot)
        if g:
            out.append(g)
    return out


def live_gain(conn: sqlite3.Connection, n_boot: int = N_BOOT) -> Gain | None:
    """The same measure on settled live predictions (locked before each match)."""
    from valo.live import settled
    rows = [s for s in settled(conn) if s.a_won is not None]
    if not rows:
        return None
    events = dict(conn.execute("SELECT match_id, event_id FROM matches"))
    p = np.array([s.p_a_win for s in rows])
    pe = np.array([s.p_a_win_elo for s in rows])
    y = np.array([s.a_won for s in rows])
    g = np.array([events.get(s.match_id, -1) for s in rows])
    return summarise_gain("live", log_loss_array(p, y) - log_loss_array(pe, y), g, n_boot)
