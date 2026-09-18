import json
import sqlite3

import pytest

from valo.db import init_db
from valo.load import load_match
from valo.parse.veto import parse_veto, picked_by
from valo.parse.vlr_match import parse_match
from valo.scrape.vlr import parse_event_match_list


# ---- veto ---------------------------------------------------------------
def test_parse_bo3_veto():
    steps = parse_veto("PRX ban Breeze; FNC ban Icebox; PRX pick Ascent; FNC pick Lotus; "
                       "PRX ban Split; FNC ban Bind; Sunset remains")
    assert [s.action for s in steps] == ["ban", "ban", "pick", "pick", "ban", "ban", "decider"]
    assert steps[0].team_tag == "PRX" and steps[-1].team_tag is None
    assert picked_by(steps) == {"Ascent": "PRX", "Lotus": "FNC", "Sunset": None}


def test_veto_handles_multiword_tags_and_whitespace():
    steps = parse_veto(" T1 ban Pearl ;  KRÜ ban Abyss; T1 pick Fracture ")
    assert [s.team_tag for s in steps] == ["T1", "KRÜ", "T1"]
    assert steps[2].map == "Fracture"


def test_veto_rejects_garbage():
    with pytest.raises(ValueError):
        parse_veto("PRX swaps Ascent")


# ---- match page ------------------------------------------------------------
def test_parse_header(synthetic_html):
    rec = parse_match(synthetic_html, 424242)
    assert rec.event_id == 9999 and rec.event_name == "Test Masters"
    assert rec.stage == "Playoffs: Upper Final"
    assert rec.date == "2025-06-14T09:00:00Z"
    assert (rec.team_a_id, rec.team_b_id) == (111, 222)
    assert (rec.score_a, rec.score_b, rec.best_of) == (2, 1, 3)
    assert (rec.team_a_tag, rec.team_b_tag) == ("ALP", "BRV")
    assert rec.warnings == []


def test_parse_maps_picks_and_sides(synthetic_html):
    rec = parse_match(synthetic_html, 424242)
    assert [m.map_name for m in rec.maps] == ["Ascent", "Lotus", "Haven"]
    assert [m.picked_by for m in rec.maps] == ["a", "b", None]
    assert [m.winner for m in rec.maps] == ["a", "b", "a"]
    assert [m.starting_side_a for m in rec.maps] == ["defence", "defence", "attack"]
    assert [r.win_type for r in rec.maps[0].rounds] == ["elim", "spike", "defuse"]


def test_parse_players(synthetic_html):
    rec = parse_match(synthetic_html, 424242)
    p = rec.maps[0].players[0]
    assert len(rec.maps[0].players) == 10
    assert (p.player_id, p.handle, p.team_tag, p.agent) == (100, "Alp0", "ALP", "Jett")
    assert (p.rating, p.acs, p.kills, p.deaths, p.kast, p.adr, p.first_kills) == (1.1, 230, 15, 15, 74, 150, 3)


def test_score_mismatch_is_flagged(synthetic_html):
    html = synthetic_html.replace('match-header-vs-score-loser">1', 'match-header-vs-score-loser">0')
    rec = parse_match(html, 1)
    assert any(w.startswith("score-mismatch:") for w in rec.warnings)


def test_missing_sections_warn_not_crash():
    rec = parse_match("<html><body></body></html>", 7)
    assert rec.status == "upcoming" and rec.maps == []
    # no veto or score is normal before a match, so no warning for those
    assert not any(w.startswith("veto-missing:") for w in rec.warnings)


# ---- loading ----------------------------------------------------------------
@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_db(c)
    return c


def test_load_round_trip(conn, synthetic_html):
    rec = parse_match(synthetic_html, 424242)
    load_match(conn, rec, event_tier=1)
    load_match(conn, rec, event_tier=1)  # idempotent re-load

    m = conn.execute("SELECT * FROM matches").fetchone()
    assert (m["winner"], m["first_ban_team"], m["parse_warnings"]) == (111, 111, None)
    maps = conn.execute("SELECT map_name, picked_by, side_chosen_by, winner FROM maps ORDER BY map_order").fetchall()
    assert [tuple(r) for r in maps] == [("Ascent", 111, 222, 111), ("Lotus", 222, 111, 222), ("Haven", None, None, 111)]
    assert conn.execute("SELECT COUNT(*) FROM vetoes").fetchone()[0] == 7
    assert conn.execute("SELECT COUNT(*) FROM player_map_stats").fetchone()[0] == 30
    assert conn.execute("SELECT COUNT(*) FROM rounds").fetchone()[0] == 6
    assert conn.execute("SELECT tier FROM events").fetchone()[0] == 1


def test_warnings_stored_as_json(conn, synthetic_html):
    import re
    rec = parse_match(re.sub(r'<div class="match-header-note">.*?</div>', "", synthetic_html), 9)  # played, no veto
    load_match(conn, rec)
    stored = conn.execute("SELECT parse_warnings FROM matches").fetchone()[0]
    assert any(w.startswith("veto-missing:") for w in json.loads(stored))


# ---- event listing -------------------------------------------------------------
def test_event_listing():
    html = """<a class="wf-module-item match-item" href="/353177/alpha-vs-bravo-test-masters-ubf">
                <div class="ml-status">Completed</div></a>
              <a class="wf-module-item match-item" href="/353178/charlie-vs-delta">
                <div class="ml-status">Upcoming</div></a>
              <a class="wf-module-item match-item" href="/353177/alpha-vs-bravo-test-masters-ubf"></a>"""
    items = parse_event_match_list(html)
    assert [(i["match_id"], i["completed"]) for i in items] == [(353177, True), (353178, False)]


# ---- events file ----------------------------------------------------------------
def test_read_events(tmp_path):
    from valo.events import read_events
    f = tmp_path / "events.csv"
    f.write_text("url,region,tier,include,note\n# a comment\n"
                 "/event/1494/champions-tour-2023-masters-tokyo,,1,1,international\n"
                 "/event/matches/1998/emea-stage-1,EMEA,1,1,\n"
                 "/event/2952/esports-world-cup-2026,,1,0,skip me\n", encoding="utf-8")
    events = read_events(f)
    assert [(e.event_id, e.region) for e in events] == [(1494, None), (1998, "emea")]
    assert len(read_events(f, include_skipped=True)) == 3


def test_bundled_events_file_is_valid():
    from pathlib import Path
    from valo.events import read_events
    events = read_events(Path(__file__).parents[1] / "config" / "events.csv")
    assert len(events) == len({e.event_id for e in events}), "duplicate event ids"
    assert all(e.event_id != 2952 for e in events)  # EWC off by default
