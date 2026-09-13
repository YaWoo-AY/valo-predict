"""Walk-forward backtest of the map model, the veto model and the series simulation.

For every month in the valid and test periods, the map model is refitted on all maps
before that month and then predicts that month: the same expanding-window retraining the
live system will do. Within the walk, every prediction uses only earlier information.

Outputs, per match: pre-veto series odds (veto model x map model, every veto enumerated),
post-veto series odds (actual veto order, pickers and starting sides), and per map the
post-veto map odds. Scored against the Elo baseline on the same matches.
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd

from valo.evaluate.metrics import calibration, summarise
from valo.features.build import FEATURE_GROUPS, FeatureBuilder, load_side_tables
from valo.evaluate.backtest import load_dataset, split_of
from valo.models.map_model import MapModel
from valo.models.veto import FORMATS, VetoModel, detect_format
from valo.ratings.elo import EloParams
from valo.ratings.series import series_score_distribution

# Chosen on the validation period (see README): groups that hurt when dropped are kept.
DEFAULT_GROUPS = ["strength", "pick_side", "players", "context"]
SCORED_SPLITS = ("valid", "test")   # development output; the holdout is only scored by holdout-report


@dataclass
class VetoInfo:
    fmt: str | None
    steps: list[tuple[str, int | None, str]]   # (action, team, map)
    pool: list[str]


def load_vetoes(conn: sqlite3.Connection) -> tuple[dict[int, VetoInfo], dict[int, list[str]]]:
    steps: dict[int, list] = defaultdict(list)
    for mid, action, team, map_name in conn.execute(
            "SELECT match_id, action, team_id, map FROM vetoes ORDER BY match_id, step"):
        steps[mid].append((action, team, map_name))
    best_of = dict(conn.execute("SELECT match_id, best_of FROM matches"))
    event_of = dict(conn.execute("SELECT match_id, event_id FROM matches"))
    # Maps used anywhere in an event (an event whose pool rotated mid-stage lists both versions).
    pools: dict[int, list[str]] = defaultdict(list)
    for mid, ss in steps.items():
        ev = event_of.get(mid)
        for _, _, mp in ss:
            if mp not in pools[ev]:
                pools[ev].append(mp)
    # A full 7-step veto touches every map in the active pool exactly once, so the set of maps
    # in a match's own veto IS its pool (public before the match; the order of choices is not
    # used). This handles pools that rotate mid-event. Otherwise fall back to the event's maps.
    def pool_for(mid: int, ss: list) -> list[str]:
        own = {mp for _, _, mp in ss}
        return sorted(own) if len(ss) == 7 and len(own) == 7 else sorted(pools[event_of.get(mid)])

    info = {mid: VetoInfo(detect_format(best_of.get(mid) or 3, [(a, t) for a, t, _ in ss]), ss, pool_for(mid, ss))
            for mid, ss in steps.items()}
    return info, {ev: sorted(p) for ev, p in pools.items()}


@dataclass
class Phase3Result:
    map_preds: pd.DataFrame
    series_preds: pd.DataFrame
    veto_ll: dict = field(default_factory=dict)
    coefficients: dict = field(default_factory=dict)
    features: list[str] = field(default_factory=list)


def run(conn: sqlite3.Connection, elo_params: EloParams, groups: list[str] | None = None, C: float = 0.03,
        verbose: bool = True, include_holdout: bool = False, feature_cfg=None,
        exclude: list[str] | None = None) -> Phase3Result:
    features = [f for g in (groups or DEFAULT_GROUPS) for f in FEATURE_GROUPS[g] if f not in (exclude or [])]
    scored = SCORED_SPLITS + (("holdout",) if include_holdout else ())
    data = load_dataset(conn)
    lineups, rounds, ratings = load_side_tables(conn)
    builder = FeatureBuilder(data, elo_params, feature_cfg, lineups, rounds, ratings)
    df = pd.DataFrame(builder.walk())
    df["month"] = df["date"].str[:7]

    months = sorted(df.loc[df["split"].isin(scored), "month"].unique())
    models = {mon: MapModel(features, "lr", C).fit(df[df["month"] < mon]) for mon in months}
    if verbose:
        print(f"  fitted {len(models)} monthly map models")
    df["p_map"] = float("nan")
    for mon, model in models.items():
        idx = df.index[(df["month"] == mon) & df["split"].isin(scored)]
        if len(idx):
            df.loc[idx, "p_map"] = model.predict(df.loc[idx])

    vetoes, _ = load_vetoes(conn)
    veto_model = VetoModel()
    series_rows = []
    veto_ll = {"model": 0.0, "uniform": 0.0, "steps": 0}

    def on_match(st, m, day):
        info = vetoes.get(m.match_id)
        mon = m.date[:7]
        model = models.get(mon) if split_of(m.date) in scored else None
        if info and model is not None:
            pool = info.pool or sorted({mp for _, _, mp in info.steps})
            # Map odds for every (map, picker) the veto could produce; side unknown pre-veto.
            grid = [(mp, pk) for mp in pool for pk in (m.team_a, m.team_b, None)]
            frame = pd.DataFrame([builder.row(st, m, day, m.team_a, m.team_b, mp, pk, None) for mp, pk in grid])
            probs = dict(zip(grid, model.predict(frame)))
            fmt = info.fmt or ("bo3" if m.best_of == 3 else "bo5")
            first_team = info.steps[0][1] if info.steps else m.team_a

            def mp_fn(name, picker):
                return probs.get((name, picker), 0.5)

            if fmt == "bo5_adv":   # the upper-bracket team is known to ban first
                orders = [(first_team, m.team_b if first_team == m.team_a else m.team_a)]
            else:                  # seed / coin flip: average both orders
                orders = [(m.team_a, m.team_b), (m.team_b, m.team_a)]
            p_pre = sum(veto_model.series_prob(fmt, f, s, m.team_a, pool, day, mp_fn, m.best_of)
                        for f, s in orders) / len(orders)

            # Post-veto: actual map order, pickers and starting sides.
            played = {mp["map_name"]: mp for mp in m.maps}
            order = [(mp, t if a == "pick" else None) for a, t, mp in info.steps if a in ("pick", "decider")]
            need = 2 * (m.best_of // 2 + 1) - 1
            post_rows = [builder.row(st, m, day, m.team_a, m.team_b, mp, pk,
                                     played.get(mp, {}).get("starting_side_a")) for mp, pk in order[:need]]
            if len(post_rows) == need:
                post_probs = list(model.predict(pd.DataFrame(post_rows)))
                dist = series_score_distribution(post_probs, m.best_of)
                win = m.best_of // 2 + 1
                p_post = sum(q for (x, _), q in dist.items() if x == win)
            else:
                dist, p_post = {}, p_pre

            ll, uni, n = veto_model.step_log_likelihood(info.steps, pool, day)
            if split_of(m.date) == "test":
                veto_ll["model"] += ll
                veto_ll["uniform"] += uni
                veto_ll["steps"] += n
            series_rows.append({"match_id": m.match_id, "date": m.date, "split": split_of(m.date),
                                "team_a": m.team_a, "team_b": m.team_b, "best_of": m.best_of, "format": fmt,
                                "p_pre": p_pre, "p_post": p_post,
                                "score_dist": {f"{x}-{y}": round(q, 4) for (x, y), q in sorted(dist.items())},
                                "a_won": int(m.winner == m.team_a)})
        if info:
            veto_model.observe(info.steps, day)

    builder.walk(on_match=on_match)
    final = MapModel(features, "lr", C).fit(df[~df["split"].isin(("test", "holdout"))])
    return Phase3Result(df[df["split"].isin(scored)].copy(), pd.DataFrame(series_rows), veto_ll,
                        final.coefficients(), features)


def compare_to_elo(conn: sqlite3.Connection, res: Phase3Result, split: str = "test") -> dict:
    elo_map = dict(conn.execute("SELECT map_id, p_a FROM bt_map_predictions WHERE model = 'elo'"))
    elo_series = {r[0]: r[1] for r in conn.execute(
        "SELECT match_id, p_pre FROM bt_series_predictions WHERE model = 'elo'")}
    mp = res.map_preds[res.map_preds["split"] == split]
    sp = res.series_preds[res.series_preds["split"] == split]
    out = {
        "map": summarise(list(mp["p_map"]), list(mp["y"])),
        "map_elo": summarise([elo_map[i] for i in mp["map_id"]], list(mp["y"])),
        "series_pre": summarise(list(sp["p_pre"]), list(sp["a_won"])),
        "series_post": summarise(list(sp["p_post"]), list(sp["a_won"])),
        "series_elo": summarise([elo_series[i] for i in sp["match_id"]], list(sp["a_won"])),
    }
    return out


def save(conn: sqlite3.Connection, res: Phase3Result, params: dict, model_name: str = "map_lr") -> int:
    metrics = {s: compare_to_elo(conn, res, s) for s in SCORED_SPLITS}
    tm = res.map_preds[res.map_preds["split"] == "test"]
    metrics["test_calibration"] = calibration(list(tm["p_map"]), list(tm["y"]))
    metrics["veto_test"] = res.veto_ll
    metrics["coefficients"] = res.coefficients
    with conn:
        cur = conn.execute("INSERT INTO bt_runs (model, created_at, params, metrics) VALUES (?, ?, ?, ?)",
                           (model_name, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            json.dumps({**params, "features": res.features}), json.dumps(metrics, default=float)))
        run_id = cur.lastrowid
        conn.execute("DELETE FROM bt_map_predictions WHERE model = ?", (model_name,))
        conn.execute("DELETE FROM bt_series_predictions WHERE model = ?", (model_name,))
        conn.executemany(
            """INSERT INTO bt_map_predictions (model, run_id, map_id, match_id, date, team_a, team_b, map_name,
                                               picked_by, p_a, a_won, split) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(model_name, run_id, int(r.map_id), int(r.match_id), r.date, int(r.team_a), int(r.team_b), r.map_name,
              None if pd.isna(r.picked_by) else int(r.picked_by), float(r.p_map), int(r.y), r.split)
             for r in res.map_preds.itertuples()])
        conn.executemany(
            """INSERT INTO bt_series_predictions (model, run_id, match_id, date, team_a, team_b, best_of,
                                                  p_pre, p_post, score_dist, a_won, split)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(model_name, run_id, int(r.match_id), r.date, int(r.team_a), int(r.team_b), int(r.best_of),
              float(r.p_pre), float(r.p_post), json.dumps(r.score_dist), int(r.a_won), r.split)
             for r in res.series_preds.itertuples()])
        # Record each match's veto format and each event's active map pool.
        vetoes, pools = load_vetoes(conn)
        conn.executemany("UPDATE matches SET veto_format = ? WHERE match_id = ?",
                         [(v.fmt, mid) for mid, v in vetoes.items()])
        conn.execute("DELETE FROM map_pool")
        conn.executemany("INSERT OR IGNORE INTO map_pool (event_id, map_name, active) VALUES (?, ?, 1)",
                         [(ev, mp) for ev, maps in pools.items() if ev is not None for mp in maps])
    return run_id


__all__ = ["run", "save", "compare_to_elo", "FORMATS", "DEFAULT_GROUPS"]


def ablate(conn: sqlite3.Connection, elo_params: EloParams, C: float = 0.03, feature_cfg=None) -> pd.DataFrame:
    """Map-level ablation on the validation period only: refit monthly without each group.

    The test period is never used here, so this is safe to use for choosing features.
    """
    import math as _m
    import numpy as np

    data = load_dataset(conn)
    lineups, rounds, ratings = load_side_tables(conn)
    df = pd.DataFrame(FeatureBuilder(data, elo_params, feature_cfg, lineups, rounds, ratings).walk())
    df["month"] = df["date"].str[:7]
    months = sorted(df.loc[df["split"] == "valid", "month"].unique())

    def walk(features):
        parts = []
        for mon in months:
            te = df[(df["month"] == mon) & (df["split"] == "valid")]
            p = MapModel(features, "lr", C).fit(df[df["month"] < mon]).predict(te)
            parts.append(pd.Series(p, index=te.index))
        p = pd.concat(parts).clip(1e-9, 1 - 1e-9)
        y = df.loc[p.index, "y"]
        return -(y * np.log(p) + (1 - y) * np.log(1 - p))

    all_feats = [f for g in FEATURE_GROUPS.values() for f in g]
    base = walk(all_feats)
    rows = [{"variant": "all groups", "log_loss": base.mean(), "change": 0.0, "se": 0.0}]
    for g, fs in FEATURE_GROUPS.items():
        loss = walk([f for f in all_feats if f not in fs])
        d = loss - base
        rows.append({"variant": f"drop {g}", "log_loss": loss.mean(), "change": d.mean(),
                     "se": d.std() / _m.sqrt(len(d))})
    return pd.DataFrame(rows)
