"""Frozen model versions and the holdout comparison.

Protocol (agreed Nov 2026):
  1. Develop fixes on the dev periods only (2024 + H1 2025). The 2025-07..2026 test period is
     "spent": it was examined while diagnosing misses.
  2. Freeze a version before looking at new data: `python -m valo freeze v1`.
  3. Once holdout matches (2027 onward) are played and scraped, `python -m valo holdout-report`
     scores the frozen version and the current candidate on them. A fix counts as proven only
     if it beats the frozen version there.

A frozen version is a small JSON file: Elo parameters + map-model settings. Re-running it
reproduces its predictions exactly, because every prediction only uses earlier matches.
"""
from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from valo.evaluate import map_backtest as mb
from valo.evaluate.backtest import load_dataset, run as elo_run
from valo.evaluate.metrics import log_loss_array
from valo.features.build import FeatureConfig
from valo.ratings.elo import EloParams

MIN_HOLDOUT_SERIES = 40   # below this, differences are mostly noise


def model_config(elo_params: EloParams, groups: list[str], C: float, feature_cfg: FeatureConfig,
                 exclude: list[str] | None = None) -> dict:
    return {"elo": elo_params.to_dict(), "map_model": {"groups": list(groups), "C": C, "exclude": list(exclude or [])},
            "features": asdict(feature_cfg)}


def freeze(path: Path, name: str, config: dict, note: str = "") -> dict:
    record = {"version": name, "frozen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "note": note, **config}
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(f"{path} already exists: frozen versions are never overwritten")
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def load_frozen(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _parts(config: dict) -> tuple[EloParams, list[str], float, FeatureConfig, list[str]]:
    return (EloParams(**config["elo"]), config["map_model"]["groups"], config["map_model"]["C"],
            FeatureConfig(**config.get("features", {})), config["map_model"].get("exclude", []))


def holdout_predictions(conn: sqlite3.Connection, config: dict) -> dict[str, dict[int, tuple[float, int]]]:
    """{kind: {id: (p, outcome)}} for the holdout, for one model version."""
    ep, groups, C, fcfg, exclude = _parts(config)
    elo = elo_run(load_dataset(conn), ep)
    res = mb.run(conn, ep, groups=groups, C=C, verbose=False, include_holdout=True, feature_cfg=fcfg,
                 exclude=exclude)
    mp = res.map_preds[res.map_preds["split"] == "holdout"]
    sp = res.series_preds[res.series_preds["split"] == "holdout"] if not res.series_preds.empty else res.series_preds
    return {
        "series (pre-veto)": {int(r.match_id): (float(r.p_pre), int(r.a_won)) for r in sp.itertuples()},
        "map": {int(r.map_id): (float(r.p_map), int(r.y)) for r in mp.itertuples()},
        "series, Elo only": {p["match_id"]: (p["p_pre"], p["a_won"]) for p in elo.series_preds
                             if p["split"] == "holdout"},
    }


def gain_vs_elo(conn: sqlite3.Connection, preds: dict):
    """One version's series gain over Elo on the holdout, with an event-bootstrap interval
    (the secondary analysis in docs/preregistration.md)."""
    from valo.evaluate.significance import summarise_gain
    model, elo = preds["series (pre-veto)"], preds["series, Elo only"]
    common = sorted(set(model) & set(elo))
    if not common:
        return None
    events = dict(conn.execute("SELECT match_id, event_id FROM matches"))
    y = np.array([model[i][1] for i in common])
    d = (log_loss_array(np.array([model[i][0] for i in common]), y)
         - log_loss_array(np.array([elo[i][0] for i in common]), y))
    return summarise_gain("holdout", d, np.array([events.get(i, -1) for i in common]))


def compare(frozen: dict, candidate: dict) -> list[dict]:
    rows = []
    for kind in frozen:
        common = sorted(set(frozen[kind]) & set(candidate[kind]))
        if not common:
            rows.append({"kind": kind, "n": 0})
            continue
        y = np.array([frozen[kind][i][1] for i in common])
        lf = log_loss_array(np.array([frozen[kind][i][0] for i in common]), y)
        lc = log_loss_array(np.array([candidate[kind][i][0] for i in common]), y)
        d = lc - lf
        rows.append({"kind": kind, "n": len(common), "frozen": lf.mean(), "candidate": lc.mean(),
                     "diff": d.mean(), "se": d.std(ddof=1) / math.sqrt(len(d)) if len(d) > 1 else float("nan")})
    return rows
