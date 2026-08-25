import json

import pytest

from valo.evaluate import holdout as ho
from valo.evaluate.backtest import load_dataset, run, save, split_of
from valo.features.build import FeatureBuilder, FeatureConfig
from valo.ratings.elo import BASE, EloModel, EloParams


def test_holdout_split_starts_2027():
    assert split_of("2026-12-31T23:59:00Z") == "test"
    assert split_of("2027-01-15T10:00:00Z") == "holdout"


def _add_holdout_matches(conn, n=4):
    for i in range(n):
        mid = 5000 + i
        conn.execute("""INSERT INTO matches (match_id, event_id, date, team_a, team_b, best_of, score_a, score_b, winner)
                        VALUES (?, 1, ?, 1, 2, 3, 2, 0, 1)""", (mid, f"2027-02-{10 + i:02d}T10:00:00Z"))
        conn.executemany("INSERT INTO vetoes (match_id, step, team_id, action, map) VALUES (?, ?, ?, ?, ?)",
                         [(mid, 1, 1, "pick", "Ascent"), (mid, 2, 2, "pick", "Bind"), (mid, 3, None, "decider", "Haven")])
        for order, (name, picker) in enumerate([("Ascent", 1), ("Bind", 2)], start=1):
            conn.execute("""INSERT INTO maps (map_id, match_id, map_name, map_order, picked_by, score_a, score_b, winner)
                            VALUES (?, ?, ?, ?, ?, 13, 7, 1)""", (90000 + i * 10 + order, mid, name, order, picker))
    conn.commit()


def test_save_never_stores_holdout(league_db):
    _add_holdout_matches(league_db)
    result = run(load_dataset(league_db), EloParams())
    assert any(p["split"] == "holdout" for p in result.series_preds)
    save(league_db, result)
    splits = {r[0] for r in league_db.execute("SELECT DISTINCT split FROM bt_series_predictions")}
    assert "holdout" not in splits
    metrics = json.loads(league_db.execute("SELECT metrics FROM bt_runs").fetchone()[0])
    assert "holdout" not in metrics


def test_freeze_never_overwrites(tmp_path):
    cfg = ho.model_config(EloParams(), ["strength"], 0.03, FeatureConfig())
    path = tmp_path / "v1.json"
    ho.freeze(path, "v1", cfg)
    with pytest.raises(FileExistsError):
        ho.freeze(path, "v1", cfg)
    assert ho.load_frozen(path)["map_model"]["groups"] == ["strength"]


def test_holdout_compare_runs_end_to_end(league_db):
    _add_holdout_matches(league_db)
    base = ho.model_config(EloParams(), ["strength", "pick_side"], 0.03, FeatureConfig())
    cand = ho.model_config(EloParams(team_cold_maps=20, team_cold_boost=1.5), ["strength", "pick_side"], 0.03,
                           FeatureConfig(experience_cap=80))
    rows = ho.compare(ho.holdout_predictions(league_db, base), ho.holdout_predictions(league_db, cand))
    by_kind = {r["kind"]: r for r in rows}
    assert by_kind["series (pre-veto)"]["n"] == 4
    assert by_kind["map"]["n"] == 8
    same = ho.compare(ho.holdout_predictions(league_db, base), ho.holdout_predictions(league_db, base))
    assert all(r["diff"] == 0 for r in same if r["n"])


def test_team_cold_start_moves_new_teams_faster():
    m = EloModel(EloParams(k=16, team_cold_maps=2, team_cold_boost=2.0))
    m.start_season(2024)
    m.ensure_team(1, "emea"); m.ensure_team(2, "emea")
    m.maps_played[2] = 50                     # team 2 is established
    m.update(1, 2, "Lotus", True)
    assert m.rating[1] - BASE == pytest.approx(16)      # 2x k * 0.5
    assert BASE - m.rating[2] == pytest.approx(8)       # 1x k * 0.5


def test_experience_cap(league_db):
    data = load_dataset(league_db)
    full = FeatureBuilder(data, EloParams()).walk()
    capped = FeatureBuilder(data, EloParams(), FeatureConfig(experience_cap=3)).walk()
    assert full[-1]["experience_diff"] == 0.0          # both teams play every match
    assert all(abs(r["experience_diff"]) <= 1e-12 for r in capped)
