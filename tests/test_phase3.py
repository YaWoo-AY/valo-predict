import numpy as np
import pandas as pd
import pytest

from valo.evaluate import map_backtest as mb
from valo.evaluate.backtest import load_dataset, run as elo_run, save as elo_save
from valo.features.build import FEATURES, FeatureBuilder
from valo.models.map_model import MapModel
from valo.models.veto import FORMATS, VetoModel, _series_win, detect_format
from valo.ratings.elo import EloParams
from valo.ratings.series import series_win_prob

POOL = ["Ascent", "Bind", "Haven", "Lotus", "Split", "Sunset", "Icebox"]


# ---- veto formats ---------------------------------------------------------------
@pytest.mark.parametrize("best_of, teams, expected", [
    (3, [1, 2, 1, 2, 1, 2, None], "bo3"),
    (5, [1, 2, 1, 2, 1, 2, None], "bo5"),
    (5, [1, 1, 1, 2, 1, 2, None], "bo5_adv"),
    (3, [1, 2, 2, 1, 2, 1, None], None),        # unusual order: not guessed
])
def test_detect_format(best_of, teams, expected):
    actions = [a for a, _ in FORMATS["bo5_adv" if expected == "bo5_adv" else "bo5" if best_of == 5 else "bo3"]]
    assert detect_format(best_of, list(zip(actions, teams))) == expected


# ---- veto model -------------------------------------------------------------------
def test_choice_probs_sum_to_one_and_learn_habits():
    v = VetoModel(prior_weight=1.0)
    for d in range(5):
        v.observe([("pick", 1, "Lotus"), ("ban", 1, "Icebox")], day=float(d))
    picks = v.choice_probs(1, "pick", POOL, day=5.0)
    assert sum(picks.values()) == pytest.approx(1.0)
    assert max(picks, key=picks.get) == "Lotus"
    other = v.choice_probs(2, "pick", POOL, day=5.0)   # no history: league prior only
    assert max(other.values()) < picks["Lotus"]


def test_new_map_gets_a_nonzero_prior():
    v = VetoModel()
    v.observe([("pick", 1, "Lotus")] * 3, day=0.0)
    probs = v.choice_probs(1, "pick", POOL + ["Corrode"], day=1.0)
    assert probs["Corrode"] > 0


def test_series_prob_bounds_and_symmetry():
    v = VetoModel()
    even = v.series_prob("bo3", 1, 2, 1, POOL, 0.0, lambda m, pk: 0.5, 3)
    assert even == pytest.approx(0.5)
    strong = v.series_prob("bo3", 1, 2, 1, POOL, 0.0, lambda m, pk: 0.8, 3)
    assert strong == pytest.approx(series_win_prob([0.8] * 3, 3))
    # A team that wins only its own pick and loses everything else, in a bo5_adv where it picks twice
    own = lambda m, pk: 0.9 if pk == 1 else 0.1
    assert v.series_prob("bo5_adv", 1, 2, 1, POOL, 0.0, own, 5) == pytest.approx(
        series_win_prob([0.9, 0.1, 0.9, 0.1, 0.1], 5))


def test_fast_series_win_matches_reference():
    for ps, bo in [([0.6, 0.4, 0.7], 3), ([0.55, 0.45, 0.6, 0.5, 0.52], 5)]:
        assert _series_win(ps, bo) == pytest.approx(series_win_prob(ps, bo))


def test_step_log_likelihood_beats_uniform_for_habitual_team():
    v = VetoModel()
    steps = [("ban", 1, "Icebox"), ("ban", 2, "Bind"), ("pick", 1, "Lotus")]
    for d in range(6):
        v.observe(steps, day=float(d))
    ll, uni, n = v.step_log_likelihood(steps, POOL, day=7.0)
    assert n == 3 and ll > uni


# ---- features and map model ------------------------------------------------------
def test_features_are_antisymmetric(league_db):
    data = load_dataset(league_db)
    b = FeatureBuilder(data, EloParams())
    captured = []

    def grab(st, m, day):
        if len(captured) < 3 and m.date >= "2024":
            fa = b.row(st, m, day, m.team_a, m.team_b, "Ascent", m.team_a, "attack")
            fb = b.row(st, m, day, m.team_b, m.team_a, "Ascent", m.team_a, "defence")
            captured.append((fa, fb))

    b.walk(on_match=grab)
    assert captured
    for fa, fb in captured:
        for k in FEATURES:
            assert fa[k] == pytest.approx(-fb[k], abs=1e-9), k


def test_features_only_see_the_past(league_db):
    rows = FeatureBuilder(load_dataset(league_db), EloParams()).walk()
    assert rows[0]["elo_diff"] == 0.0 and rows[0]["experience_diff"] == 0.0
    assert rows[-1]["elo_diff"] > 0        # team 1 always wins, so it is ahead by the end


@pytest.mark.parametrize("kind", ["lr", "hgb"])
def test_map_model_is_symmetric(kind):
    rng = np.random.default_rng(0)
    df = pd.DataFrame(rng.normal(size=(400, 3)), columns=["x1", "x2", "x3"])
    df["y"] = (df["x1"] + rng.normal(scale=1.0, size=400) > 0).astype(int)
    m = MapModel(["x1", "x2", "x3"], kind).fit(df)
    p = m.predict(df)
    q = m.predict(-df[["x1", "x2", "x3"]].assign(y=0))
    assert np.allclose(p + q, 1.0)
    assert p[df["x1"] > 1].mean() > 0.6


# ---- end to end -----------------------------------------------------------------------
def test_phase3_run_and_save(league_db):
    elo_save(league_db, elo_run(load_dataset(league_db), EloParams()))
    res = mb.run(league_db, EloParams(), verbose=False)
    assert not res.map_preds.empty and not res.series_preds.empty
    assert res.series_preds["p_pre"].between(0, 1).all()
    assert set(res.series_preds["format"]) == {"bo3"}
    run_id = mb.save(league_db, res, {"C": 0.03})
    assert league_db.execute("SELECT COUNT(*) FROM bt_series_predictions WHERE model = 'map_lr'").fetchone()[0] \
        == len(res.series_preds)
    # The synthetic vetoes list only picks + decider, so they match no full format: stored as unknown,
    # while the simulation falls back to the plain bo3 order.
    assert league_db.execute("SELECT veto_format FROM matches LIMIT 1").fetchone()[0] is None
    assert league_db.execute("SELECT COUNT(*) FROM map_pool").fetchone()[0] == 3
    assert run_id > 0
    cmp = mb.compare_to_elo(league_db, res, "test")
    assert {"map", "map_elo", "series_pre", "series_elo"} <= set(cmp)
