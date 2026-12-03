import math

import pytest

from valo.evaluate.backtest import load_dataset, run
from valo.features.build import FeatureBuilder, FeatureConfig
from valo.ratings.elo import BASE, EloModel, EloParams
from valo.dates import to_day
from valo.ratings.tier2 import Tier2History
from valo.scrape.vlr import parse_team_match_list


def _add_tier2(conn, team=1, opp=9, n=6, wins=5, start_day=1, month="2023-12", rating=1.3):
    """n tier 2 maps for `team` (wins of them) in a Challengers event, one map per match."""
    conn.execute("INSERT OR IGNORE INTO events (event_id, name, tier) VALUES (99, 'Challengers', 2)")
    conn.execute("INSERT OR IGNORE INTO teams (team_id, name) VALUES (?, 'Opp')", (opp,))
    conn.execute("INSERT OR IGNORE INTO players (player_id, handle) VALUES (501, 'rookie')")
    for i in range(n):
        mid, map_id = 8000 + i, 98000 + i
        winner = team if i < wins else opp
        conn.execute("""INSERT INTO matches (match_id, event_id, date, team_a, team_b, best_of, score_a, score_b, winner)
                        VALUES (?, 99, ?, ?, ?, 1, ?, ?, ?)""",
                     (mid, f"{month}-{start_day + i:02d}T10:00:00Z", team, opp, int(winner == team),
                      int(winner != team), winner))
        conn.execute("""INSERT INTO maps (map_id, match_id, map_name, map_order, score_a, score_b, winner)
                        VALUES (?, ?, 'Ascent', 1, 13, 5, ?)""", (map_id, mid, winner))
        conn.execute("""INSERT INTO player_map_stats (map_id, player_id, team_id, rating) VALUES (?, 501, ?, ?)""",
                     (map_id, team, rating))
    conn.commit()


def test_tier2_never_enters_the_tier1_dataset(league_db):
    before = load_dataset(league_db)
    _add_tier2(league_db)
    after = load_dataset(league_db)
    assert [m.match_id for m in after.matches] == [m.match_id for m in before.matches]
    assert league_db.execute("SELECT COUNT(*) FROM tier1_matches").fetchone()[0] == len(before.matches)
    assert after.tier2.team_record(1, to_day("2024-06-01T00:00:00Z")) == (5.0, 6)


def test_tier2_windows_are_point_in_time(league_db):
    _add_tier2(league_db)
    h = Tier2History.from_db(league_db)
    assert h.team_record(1, to_day("2023-12-01T09:00:00Z")) == (0.0, 0)          # before any match
    assert h.team_record(1, to_day("2023-12-03T10:00:00Z")) == (2.0, 2)          # strictly before day 3
    assert h.team_record(1, to_day("2025-06-01T00:00:00Z"), window=365) == (0.0, 0)  # too old
    r, n = h.player_rating(501, to_day("2024-01-01T00:00:00Z"))
    assert (round(r, 6), n) == (1.3, 6)
    assert h.player_rating(777, to_day("2024-01-01T00:00:00Z")) == (1.0, 0)


def test_team_seed_formula(league_db):
    _add_tier2(league_db)
    h = Tier2History.from_db(league_db)
    day = to_day("2024-06-01T00:00:00Z")
    wr = (5 + 0.5 * 10) / (6 + 10)
    assert h.team_seed(1, day, scale=0.5) == pytest.approx(0.5 * 400 * math.log10(wr / (1 - wr)))
    assert h.team_seed(1, day, scale=0.0) == 0.0
    assert h.team_seed(42, day, scale=0.5) == 0.0                              # no tier 2 record


def test_elo_seed_only_for_newcomers_after_opening_season():
    m = EloModel(EloParams(new_team_gap=50))
    m.start_season(2023)
    m.ensure_team(1, "emea", seed=80)                 # opening season: seed ignored
    assert m.rating[1] == BASE
    m.start_season(2024)
    m.ensure_team(2, "emea", seed=80)
    assert m.rating[2] == pytest.approx(BASE - 50 + 80)


def test_seeding_off_changes_nothing(league_db):
    plain = run(load_dataset(league_db), EloParams(t2_scale=0.5))
    _add_tier2(league_db)
    off = run(load_dataset(league_db), EloParams())
    base = run(load_dataset(league_db), EloParams())
    assert [p["p_a"] for p in off.map_preds] == [p["p_a"] for p in base.map_preds]
    assert plain.map_preds                              # (no tier 2 data: scale has nothing to use)


def test_player_prior_uses_discounted_tier2_rating(league_db):
    _add_tier2(league_db)
    data = load_dataset(league_db)
    day = to_day("2024-06-01T00:00:00Z")
    on = FeatureBuilder(data, EloParams(), FeatureConfig(t2_player_discount=0.5))
    off = FeatureBuilder(data, EloParams(), FeatureConfig())
    assert on._player_prior(501, day) == pytest.approx(1.0 + 0.5 * 0.3)
    assert off._player_prior(501, day) == 1.0
    assert on._player_prior(12345, day) == 1.0


def test_parse_team_match_list():
    html = """<a href="/team/2593/fnatic">team</a>
              <a class="wf-card m-item" href="/353177/fnatic-vs-x-challengers"><div>2023/11/05</div> FNC 2:0 X</a>
              <a class="wf-card m-item" href="/353100/fnatic-vs-y">no date here</a>
              <a href="/353177/fnatic-vs-x-challengers">dup</a>"""
    assert parse_team_match_list(html) == [{"match_id": 353177, "date": "2023-11-05"},
                                           {"match_id": 353100, "date": None}]


def test_scrape_tier2_end_to_end(league_db, synthetic_html, monkeypatch, tmp_path):
    """The command finds the newcomer, reads its history, loads only in-window tier 2 matches."""
    import valo.cli.data as cli_data
    from valo.cli import main
    first = league_db.execute("SELECT MIN(date) FROM tier1_matches").fetchone()[0][:10]   # 2023-03-...
    in_window = synthetic_html.replace("/team/111/", "/team/1/").replace("/team/222/", "/team/9/") \
                              .replace("2025-06-14", "2022-12-01")
    too_old = in_window.replace("2022-12-01", "2020-01-01")
    listing = ('<a href="/701/x-vs-y"><div>2022/12/01</div></a><a href="/702/x-vs-z"><div>2020/01/01</div></a>'
               '<a href="/1000/league-match"><div>2023/03/10</div></a>')
    pages = {"https://www.vlr.gg/team/matches/1/?group=completed&page=1": listing,
             "https://www.vlr.gg/701": in_window, "https://www.vlr.gg/702": too_old}

    class FakeFetcher:
        def get(self, url, refresh=False):
            return pages.get(url, "<html></html>")

    league_db.execute("INSERT INTO teams (team_id, name) VALUES (9, 'Opp')")
    league_db.commit()
    monkeypatch.setattr(cli_data, "Fetcher", FakeFetcher)
    monkeypatch.setattr(cli_data, "open_db", lambda: league_db)
    main(["scrape-tier2", "--since", "2023-01-01", "--window", "365", "--max-pages", "1"])
    tiers = dict(league_db.execute("SELECT m.match_id, e.tier FROM matches m JOIN events e USING (event_id) WHERE m.match_id IN (701, 702)"))
    assert tiers == {701: 2}                       # in-window match loaded as tier 2; 2020 match skipped
    assert first > "2022-12-01"
    assert league_db.execute("SELECT COUNT(*) FROM tier1_matches WHERE match_id = 701").fetchone()[0] == 0


def test_tune_tier2_runs_and_changes_nothing(league_db, monkeypatch, capsys, tmp_path):
    import valo.cli.model as cli_model
    from valo import config
    from valo.cli import main
    _add_tier2(league_db)
    monkeypatch.setattr(cli_model, "open_db", lambda: league_db)
    monkeypatch.setattr(config, "ELO_PARAMS_PATH", tmp_path / "none.json")
    monkeypatch.setattr(config, "MAP_MODEL_PATH", tmp_path / "none2.json")
    main(["tune-tier2"])
    out = capsys.readouterr().out
    assert "seed scale x new-team gap" in out and "-> best: scale" in out
    assert "discount 0.5" in out and "Nothing was changed" in out
    assert not list(tmp_path.iterdir())
