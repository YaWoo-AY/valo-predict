"""The model's current settings (config/*.json) and the frozen versions (config/frozen/).

One place to read them, so the CLI, the scheduled job and the exporter can't drift apart.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from valo import config
from valo.features.build import FeatureConfig
from valo.ratings.elo import EloParams

DEFAULT_GROUPS = ["strength", "pick_side", "players", "context"]
DEFAULT_C = 0.03


@dataclass
class MapSettings:
    """The map model's settings: feature groups, regularisation, feature options, dropped features."""
    groups: list[str] = field(default_factory=lambda: list(DEFAULT_GROUPS))
    C: float = DEFAULT_C
    features: FeatureConfig = field(default_factory=FeatureConfig)
    exclude: list[str] = field(default_factory=list)


def load_elo_params() -> EloParams:
    """config/elo_params.json; keys starting with "_" are notes. Defaults when the file is missing."""
    path = config.ELO_PARAMS_PATH
    if not path.exists():
        return EloParams()
    raw = json.loads(path.read_text(encoding="utf-8"))
    return EloParams(**{k: v for k, v in raw.items() if not k.startswith("_")})


def save_elo_params(params: EloParams, note: str) -> None:
    path = config.ELO_PARAMS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"_note": note, **params.to_dict()}, indent=2), encoding="utf-8")


def load_map_settings() -> MapSettings:
    """config/map_model.json. Defaults when the file is missing."""
    path = config.MAP_MODEL_PATH
    raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return MapSettings(groups=raw.get("groups", list(DEFAULT_GROUPS)), C=float(raw.get("C", DEFAULT_C)),
                       features=FeatureConfig(**raw.get("features", {})), exclude=raw.get("exclude", []))


def current_config() -> dict:
    """The current settings as one dict, in the same shape as a frozen version."""
    from valo.evaluate.holdout import model_config
    ms = load_map_settings()
    return model_config(load_elo_params(), ms.groups, ms.C, ms.features, ms.exclude)


def frozen_versions() -> list[str]:
    return sorted(p.stem for p in config.FROZEN_DIR.glob("*.json"))


def version_name() -> str:
    """The frozen version whose settings equal the current ones, e.g. "v3 (candidate)";
    otherwise "unfrozen candidate"."""
    from valo.evaluate.holdout import _parts, load_frozen, model_config
    current = current_config()
    for path in sorted(config.FROZEN_DIR.glob("*.json")):
        frozen = load_frozen(path)
        # Re-built through the dataclasses, so settings added later take their (off) defaults.
        if model_config(*_parts(frozen)) == current:
            return f"{frozen['version']} (candidate)"
    return "unfrozen candidate"


def make_predictor(conn: sqlite3.Connection):
    """A Predictor with the current settings: replays the history and fits the map model."""
    from valo.predict import Predictor
    ms = load_map_settings()
    return Predictor(conn, load_elo_params(), ms.groups, ms.C, ms.features, ms.exclude)
