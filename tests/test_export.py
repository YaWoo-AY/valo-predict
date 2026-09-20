import json
import re
import sqlite3

import pytest

from valo.db import init_db
from valo.evaluate import map_backtest as mb
from valo.evaluate.backtest import load_dataset, run as elo_run, save as elo_save
from valo.export import schemas as S
from valo.export import write_json as wj
from valo.load import load_match
from valo.parse.vlr_match import parse_match
from valo.predict import Predictor
from valo.ratings.elo import EloParams


@pytest.fixture
def exported_db(league_db):
    conn = league_db
    conn.executemany("UPDATE teams SET tag = ?, region = 'emea' WHERE team_id = ?", [("ONE", 1), ("TWO", 2)])
    for mid in range(1000, 1024):   # give the synthetic league a full 7-map veto
        conn.execute("DELETE FROM vetoes WHERE match_id = ?", (mid,))
        conn.executemany("INSERT INTO vetoes (match_id, step, team_id, action, map) VALUES (?, ?, ?, ?, ?)",
                         [(mid, 1, 1, "ban", "Icebox"), (mid, 2, 2, "ban", "Split"), (mid, 3, 1, "pick", "Ascent"),
                          (mid, 4, 2, "pick", "Bind"), (mid, 5, 1, "ban", "Lotus"), (mid, 6, 2, "ban", "Sunset"),
                          (mid, 7, None, "decider", "Haven")])
    conn.commit()
    elo_save(conn, elo_run(load_dataset(conn), EloParams()))
    mb.save(conn, mb.run(conn, EloParams(), verbose=False), {"C": 0.03})
    return conn


def test_predictor_outputs_are_consistent(exported_db):
    pred = Predictor(exported_db, EloParams(), mb.DEFAULT_GROUPS)
    assert pred.current_pool == sorted(["Icebox", "Split", "Ascent", "Bind", "Lotus", "Sunset", "Haven"])
    r = pred.predict("ONE", 2, 3, date="2026-01-01T00:00:00Z")
    assert r["p_win"] > 0.5                                   # team 1 won every match
    assert sum(r["scores"].values()) == pytest.approx(1.0)
    assert sum(m["p_selected"] for m in r["maps"].values()) == pytest.approx(3.0)
    assert all(x["team"] in ("T1", "T2") for x in r["reasons"])
    with pytest.raises(KeyError):
        pred.team("nobody")


def test_export_writes_valid_files(exported_db, tmp_path):
    pred = Predictor(exported_db, EloParams(), mb.DEFAULT_GROUPS)
    files = {
        "predictions.json": wj.predictions_file(exported_db, pred, mock_upcoming=1),
        "results.json": wj.results_file(exported_db),
        "teams.json": wj.teams_file(exported_db, pred, active_days=5000),
        "metrics.json": wj.metrics_file(exported_db),
        "meta.json": wj.meta_file(exported_db, pred, "test", ["v1"], {"results": 1}),
    }
    paths = wj.write_all(tmp_path, files)
    assert {p.name for p in paths} == set(S.FILES)
    for p in paths:
        data = json.loads(p.read_text(encoding="utf-8"))
        assert data["schema_version"] == S.SCHEMA_VERSION
        S.FILES[p.name].model_validate(data)                   # round-trips through the schema
    preds = json.loads((tmp_path / "predictions.json").read_text())["predictions"]
    assert len(preds) == 1 and preds[0]["mock"] is True and preds[0]["match_id"] is None
    results = json.loads((tmp_path / "results.json").read_text())["results"]
    assert results and all(re.match(r"^\d-\d$", r["score"]) for r in results)
    teams = json.loads((tmp_path / "teams.json").read_text())["teams"]
    assert [t["rating_rank"] for t in teams] == [1, 2] and teams[0]["rating_history"]
    assert not list(tmp_path.glob("*.tmp"))


def test_schema_rejects_bad_data():
    with pytest.raises(Exception):
        S.ScoreProb(score="two-one", p=0.5)
    with pytest.raises(Exception):
        S.MapOutlook(map="Ascent", p_selected=1.5, picked_by_a=0, picked_by_b=0, decider=0,
                     p_a_if_a_picks=0.5, p_a_if_b_picks=0.5, p_a_if_decider=0.5)
    with pytest.raises(Exception):
        S.TeamBrief(team_id=1, name="x", region="mars")


def test_json_schema_files(tmp_path):
    paths = wj.write_schemas(tmp_path)
    assert len(paths) == 5 and all(json.loads(p.read_text())["type"] == "object" for p in paths)


def test_upcoming_page_parses_and_exports(synthetic_html, exported_db, tmp_path):
    # Strip the maps, veto and score: what VLR shows before a match starts.
    html = synthetic_html.split('<div class="vm-stats-game" data-game-id="all">')[0] + "</body></html>"
    html = re.sub(r'<div class="match-header-note">.*?</div>', "", html)
    html = re.sub(r'<div class="js-spoiler">.*?</div>', '<div class="sp-alt">vs.</div>', html)
    html = html.replace("/team/111/", "/team/1/").replace("/team/222/", "/team/2/").replace("2025-06-14", "2099-01-01")
    rec = parse_match(html, 777)
    assert rec.status == "upcoming" and rec.warnings == []
    load_match(exported_db, rec, event_tier=1)
    assert exported_db.execute("SELECT status FROM matches WHERE match_id = 777").fetchone()[0] == "upcoming"
    pred = Predictor(exported_db, EloParams(), mb.DEFAULT_GROUPS)     # upcoming match must not break training
    out = wj.predictions_file(exported_db, pred)
    assert [p.match_id for p in out.predictions] == [777] and out.predictions[0].mock is False
