import sqlite3

import pytest

from valo.db import init_db
from valo.evaluate.backtest import load_dataset, run, save, split_of
from valo.evaluate.metrics import calibration, log_loss, summarise
from valo.ratings.elo import BASE, EloModel, EloParams, expected
from valo.ratings.series import series_score_distribution, series_win_prob


# ---- series maths ------------------------------------------------------------
def test_series_even_odds():
    assert series_win_prob([0.5] * 3, 3) == pytest.approx(0.5)
    assert series_win_prob([0.5] * 5, 5) == pytest.approx(0.5)


def test_bo3_formula():
    p1, p2, p3 = 0.6, 0.4, 0.7
    exact = p1 * p2 + p1 * (1 - p2) * p3 + (1 - p1) * p2 * p3
    assert series_win_prob([p1, p2, p3], 3) == pytest.approx(exact)


def test_score_distribution_sums_to_one_and_has_valid_scores():
    dist = series_score_distribution([0.55, 0.45, 0.6, 0.5, 0.52], 5)
    assert sum(dist.values()) == pytest.approx(1.0)
    assert set(dist) == {(3, 0), (3, 1), (3, 2), (0, 3), (1, 3), (2, 3)}


def test_series_needs_enough_maps():
    with pytest.raises(ValueError):
        series_win_prob([0.5, 0.5], 3)


# ---- Elo ---------------------------------------------------------------------
def test_expected_is_symmetric():
    assert expected(0) == 0.5
    assert expected(100) + expected(-100) == pytest.approx(1.0)


def test_update_is_zero_sum_and_moves_toward_winner():
    m = EloModel(EloParams(k=32, k_map=0))
    m.start_season(2024)
    m.ensure_team(1, "emea"); m.ensure_team(2, "emea")
    p = m.update(1, 2, "Ascent", a_won=True)
    assert p == 0.5
    assert m.rating[1] == pytest.approx(BASE + 16) and m.rating[2] == pytest.approx(BASE - 16)


def test_pick_bonus_favours_the_picker():
    m = EloModel(EloParams(pick_bonus=20))
    m.start_season(2024)
    m.ensure_team(1, "emea"); m.ensure_team(2, "emea")
    assert m.p_map(1, 2, "Lotus", picker=1) > 0.5 > m.p_map(1, 2, "Lotus", picker=2)
    assert m.p_map(1, 2, "Lotus") == 0.5


def test_cold_start_map_offset_moves_faster_then_settles():
    m = EloModel(EloParams(k=0, k_map=10, cold_maps=2, cold_boost=3))
    m.start_season(2024)
    m.ensure_team(1, "emea"); m.ensure_team(2, "emea")
    steps = []
    for _ in range(4):
        before = m.offset.get((1, "Abyss"), 0.0)
        m.update(1, 2, "Abyss", a_won=True)
        steps.append(m.offset[(1, "Abyss")] - before)
    assert steps[0] > steps[2] * 2          # boosted while cold
    assert m.offset.get((1, "Lotus"), 0.0) == 0.0  # unseen map = prior of 0


def test_season_reversion_and_new_team_gap():
    m = EloModel(EloParams(season_revert=0.5, new_team_gap=50))
    m.start_season(2023)
    m.ensure_team(1, "pacific")
    m.rating[1] = BASE + 100
    m.start_season(2024)
    assert m.rating[1] == pytest.approx(BASE + 50)
    m.ensure_team(9, "pacific")           # first seen after the opening season
    assert m.rating[9] == pytest.approx(BASE + 50 - 50)


def test_region_term_moves_only_on_cross_region_maps():
    m = EloModel(EloParams(k_region=8))
    m.start_season(2024)
    for t, r in ((1, "emea"), (2, "emea"), (3, "pacific")):
        m.ensure_team(t, r)
    m.update(1, 2, "Bind", True)
    assert m.region_strength == {}
    m.update(1, 3, "Bind", True)
    assert m.region_strength["emea"] > 0 > m.region_strength["pacific"]


def test_margin_weight_rewards_bigger_wins():
    def gain(score_b):
        m = EloModel(EloParams(k=32, margin_weight=1.0))
        m.start_season(2024)
        m.ensure_team(1, "emea"); m.ensure_team(2, "emea")
        m.update(1, 2, "Haven", True, rounds_a=13, rounds_b=score_b)
        return m.rating[1] - BASE
    assert gain(2) > gain(11) > 0


# ---- metrics -------------------------------------------------------------------
def test_metrics():
    assert log_loss([0.5, 0.5], [1, 0]) == pytest.approx(0.6931, abs=1e-4)
    s = summarise([0.9, 0.2], [1, 0])
    assert s["accuracy"] == 1.0 and s["n"] == 2
    cal = calibration([0.15, 0.95, 0.91], [0, 1, 0])
    assert [b["n"] for b in cal] == [1, 2]


def test_split_boundaries():
    assert split_of("2023-08-01T00:00:00Z") == "burnin"
    assert split_of("2024-06-01T00:00:00Z") == "train"
    assert split_of("2025-06-30T23:00:00Z") == "valid"
    assert split_of("2025-07-01T00:00:00Z") == "test"


# ---- backtest end to end on a tiny synthetic league -------------------------------
@pytest.fixture
def league_db():
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    conn.execute("INSERT INTO events (event_id, name, tier, region) VALUES (1, 'League', 1, 'emea')")
    for t in (1, 2):
        conn.execute("INSERT INTO teams (team_id, name) VALUES (?, ?)", (t, f"T{t}"))
    map_id = 100
    for i, year in enumerate(["2023", "2024", "2025", "2025"] * 6):
        mid = 1000 + i
        month = "03" if i % 2 else "09"
        conn.execute("""INSERT INTO matches (match_id, event_id, date, team_a, team_b, best_of, score_a, score_b, winner)
                        VALUES (?, 1, ?, 1, 2, 3, 2, 0, 1)""", (mid, f"{year}-{month}-{10 + i % 15:02d}T10:00:00Z"))
        conn.executemany("INSERT INTO vetoes (match_id, step, team_id, action, map) VALUES (?, ?, ?, ?, ?)",
                         [(mid, 1, 1, "pick", "Ascent"), (mid, 2, 2, "pick", "Bind"), (mid, 3, None, "decider", "Haven")])
        for order, (name, picker) in enumerate([("Ascent", 1), ("Bind", 2)], start=1):
            map_id += 1
            conn.execute("""INSERT INTO maps (map_id, match_id, map_name, map_order, picked_by, score_a, score_b, winner)
                            VALUES (?, ?, ?, ?, ?, 13, 7, 1)""", (map_id, mid, name, order, picker))
    conn.commit()
    return conn


def test_backtest_learns_the_stronger_team_and_saves(league_db):
    data = load_dataset(league_db)
    result = run(data, EloParams(k=32))
    first, last = result.series_preds[0], result.series_preds[-1]
    assert first["p_pre"] == pytest.approx(0.5)
    assert last["p_pre"] > 0.7                      # team 1 always wins
    assert all(p["p_a"] <= 1 for p in result.map_preds)
    run_id = save(league_db, result)
    assert league_db.execute("SELECT COUNT(*) FROM bt_map_predictions").fetchone()[0] == len(result.map_preds)
    assert league_db.execute("SELECT region FROM teams WHERE team_id = 1").fetchone()[0] == "emea"
    save(league_db, result)                          # re-run replaces predictions, keeps run history
    assert league_db.execute("SELECT COUNT(*) FROM bt_series_predictions").fetchone()[0] == len(result.series_preds)
    assert league_db.execute("SELECT COUNT(*) FROM bt_runs").fetchone()[0] == 2 and run_id == 1


def test_app_queries(league_db):
    from valo import app_data as q
    save(league_db, run(load_dataset(league_db), EloParams()))
    assert q.latest_run(league_db)["run_id"] == 1
    assert {"split", "prediction", "log_loss"} <= set(q.metrics_table(q.latest_run(league_db)).columns)
    series = q.series_table(league_db)
    assert len(series) == 24 and set(series["score"]) == {"2-0"}
    assert len(q.match_maps(league_db, 1023)) == 2
    assert sum(q.score_distribution(league_db, 1023).values()) == pytest.approx(1.0, abs=1e-3)
    assert not q.ratings_df(league_db, active_since="2000").empty
    assert q.biggest_misses(league_db, split="test").empty   # favourite always won
