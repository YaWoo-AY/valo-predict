"""Team logos (parse, store, download, export) and per-team player stats."""
import json
from pathlib import Path

from valo.evaluate import map_backtest as mb
from valo.export import schemas as S
from valo.export import write_json as wj
from valo.load import _update_logo
from valo.parse.vlr_match import parse_match
from valo.scrape.fetch import Fetcher
from valo.predict import Predictor
from valo.ratings.elo import EloParams

REAL = Path(__file__).parent / "fixtures" / "real"


def test_logo_urls_parsed_from_match_header():
    rec = parse_match((REAL / "378829.html").read_text(encoding="utf-8"), 378829)
    assert rec.team_a_logo == "https://owcdn.net/img/62c82049253b2.png"
    assert rec.team_b_logo == "https://owcdn.net/img/637b755224c12.png"


def test_newest_logo_wins_regardless_of_load_order(league_db):
    _update_logo(league_db, 1, "https://owcdn.net/img/new.png", "2025-06-01T10:00:00Z")
    _update_logo(league_db, 1, "https://owcdn.net/img/old.png", "2024-01-01T10:00:00Z")   # older page, reparsed later
    assert league_db.execute("SELECT logo_url FROM teams WHERE team_id = 1").fetchone()[0].endswith("new.png")
    _update_logo(league_db, 1, "https://owcdn.net/img/rebrand.png", "2025-09-01T10:00:00Z")
    assert league_db.execute("SELECT logo_url FROM teams WHERE team_id = 1").fetchone()[0].endswith("rebrand.png")
    _update_logo(league_db, 1, None, "2026-01-01T10:00:00Z")                               # placeholder: no change
    assert league_db.execute("SELECT logo_url FROM teams WHERE team_id = 1").fetchone()[0].endswith("rebrand.png")


def test_logo_filename_changes_with_url_and_keeps_extension():
    a = wj.logo_filename(7, "https://owcdn.net/img/abc.png")
    assert a.startswith("7-") and a.endswith(".png")
    assert wj.logo_filename(7, "https://owcdn.net/img/abc.png") == a
    assert wj.logo_filename(7, "https://owcdn.net/img/xyz.png") != a
    assert wj.logo_filename(7, "https://owcdn.net/img/x.svg").endswith(".svg")
    assert wj.logo_filename(7, "https://owcdn.net/img/x").endswith(".png")


class _BytesSession:
    headers: dict = {}

    def __init__(self):
        self.calls = []

    def get(self, url, timeout=None):
        self.calls.append(url)

        class R:
            status_code, ok, text, content, headers = 200, True, "", b"\x89PNG fake", {}

            def raise_for_status(self):
                pass
        return R()


def test_download_saves_bytes_once(tmp_path):
    session = _BytesSession()
    f = Fetcher(cache_dir=tmp_path / "cache", delay=0, session=session, check_robots=False)
    dest = tmp_path / "logos" / "1-abc.png"
    f.download("https://owcdn.net/img/a.png", dest)
    f.download("https://owcdn.net/img/a.png", dest)
    assert dest.read_bytes() == b"\x89PNG fake" and len(session.calls) == 1


def test_fetch_logos_replaces_old_file_and_export_points_to_it(exported_db, tmp_path):
    logos = tmp_path / "logos"
    logos.mkdir()
    (logos / "1-oldoldol.png").write_bytes(b"old")
    exported_db.execute("UPDATE teams SET logo_url = 'https://owcdn.net/img/one.png' WHERE team_id = 1")
    fetcher = Fetcher(cache_dir=tmp_path / "c", delay=0, session=_BytesSession(), check_robots=False)
    new, blocked = wj.fetch_logos(exported_db, fetcher, logos, [1, 2])
    assert (new, blocked) == (1, False)
    assert [p.name for p in logos.iterdir()] == [wj.logo_filename(1, "https://owcdn.net/img/one.png")]
    pred = Predictor(exported_db, EloParams(), mb.DEFAULT_GROUPS)
    teams = {t.team_id: t for t in wj.teams_file(exported_db, pred, active_days=5000, logos_dir=logos).teams}
    assert teams[1].logo == f"logos/{wj.logo_filename(1, 'https://owcdn.net/img/one.png')}"
    assert teams[2].logo is None


def _add_stats(conn):
    conn.executemany("INSERT INTO players (player_id, handle) VALUES (?, ?)",
                     [(10, "ace"), (11, "bolt"), (20, "sub")])
    maps = [r[0] for r in conn.execute(
        "SELECT mp.map_id FROM maps mp JOIN matches m ON m.match_id = mp.match_id WHERE m.date >= '2025' ORDER BY mp.map_id")]
    for i, map_id in enumerate(maps):
        conn.execute("""INSERT INTO player_map_stats (map_id, player_id, team_id, agent, rating, acs, kills, deaths,
                        assists, kast, adr, hs_pct, first_kills, first_deaths) VALUES (?, 10, 1, ?, 1.30, 260, 20, 10, 4, 75, 160, 30, 3, 1)""",
                     (map_id, "Jett" if i % 3 else "Raze"))
        conn.execute("""INSERT INTO player_map_stats (map_id, player_id, team_id, agent, rating, acs, kills, deaths,
                        assists, kast, adr, hs_pct, first_kills, first_deaths) VALUES (?, 11, 1, 'Omen', 0.90, 180, 12, 15, 8, 70, 120, 20, 1, 2)""",
                     (map_id,))
    # a one-map stand-in for team 1: too few maps to be listed
    conn.execute("""INSERT INTO player_map_stats (map_id, player_id, team_id, agent, rating, acs, kills, deaths,
                    assists, kast, adr, hs_pct, first_kills, first_deaths) VALUES (?, 20, 1, 'Sova', 1.0, 200, 15, 15, 5, 70, 130, 25, 1, 1)""",
                 (maps[0],))
    return len(maps)


def test_player_stats_aggregate_per_team(exported_db):
    n = _add_stats(exported_db)
    stats = wj.player_stats(exported_db, "2025-01-01", rosters={1: {10, 11}})
    rows = {p.handle: p for p in stats[1]}
    assert set(rows) == {"ace", "bolt"}                       # the 1-map stand-in is dropped
    ace, bolt = rows["ace"], rows["bolt"]
    assert ace.maps == n and ace.in_roster and ace.rating == 1.3 and ace.kd == 2.0
    assert ace.kills == 20 * n and ace.first_kills == 3 * n
    assert ace.agents[0] == "Jett" and set(ace.agents) == {"Jett", "Raze"}
    assert bolt.kd == 0.8 and bolt.agents == ["Omen"]
    assert [p.handle for p in stats[1]] == ["ace", "bolt"]    # best rating first


def test_teams_file_includes_players_and_validates(exported_db, tmp_path):
    _add_stats(exported_db)
    pred = Predictor(exported_db, EloParams(), mb.DEFAULT_GROUPS)
    teams = wj.teams_file(exported_db, pred, active_days=5000, stats_days=5000)
    wj.write_all(tmp_path, {"teams.json": teams})
    data = json.loads((tmp_path / "teams.json").read_text())
    assert data["schema_version"] == S.SCHEMA_VERSION and data["stats_since"]
    one = next(t for t in data["teams"] if t["team_id"] == 1)
    assert {p["handle"] for p in one["players"]} >= {"ace", "bolt"}


class _VlrSession:
    """Team pages return a header logo; everything else is image bytes. Records request URLs."""
    def __init__(self, night_src="//owcdn.net/img/night1.png"):
        self.headers, self.calls, self.night_src = {}, [], night_src

    def get(self, url, timeout=None):
        self.calls.append(url)
        page = "/team/" in url
        src = self.night_src

        class R:
            status_code, ok, headers = 200, True, {}
            text = (f'<div class="wf-avatar team-header-logo"><img src="{src}"></div>' if page else "")
            content = b"" if page else b"\x89PNG"

            def raise_for_status(self):
                pass
        return R()



def test_team_page_logo_parser():
    from valo.scrape.vlr import parse_team_logo
    assert parse_team_logo('<div class="wf-avatar team-header-logo"><img src="//owcdn.net/img/a.png"></div>') \
        == "https://owcdn.net/img/a.png"
    assert parse_team_logo('<div class="team-header-logo"><img src="/img/vlr/tmp/vlr.png"></div>') is None
    assert parse_team_logo("<html></html>") is None


def test_night_cookie_is_sent():
    from valo import config
    session = _VlrSession()
    Fetcher(delay=0, session=session, check_robots=False, cookies=config.VLR_NIGHT_COOKIES)
    assert session.headers["Cookie"] == "settings=%7B%22dark_mode%22%3A1%7D"


def test_both_logo_versions_kept_and_night_looked_up_once_per_logo(exported_db, tmp_path):
    exported_db.execute("UPDATE teams SET logo_url = 'https://owcdn.net/img/day1.png' WHERE team_id = 1")
    session = _VlrSession()
    f = Fetcher(cache_dir=tmp_path / "night", delay=0, session=session, check_robots=False)
    logos = tmp_path / "logos"
    assert wj.fetch_logos(exported_db, f, logos, [1]) == (2, False)
    day_file = wj.logo_filename(1, "https://owcdn.net/img/day1.png")
    night_file = wj.logo_filename(1, "https://owcdn.net/img/night1.png")
    assert sorted(p.name for p in logos.iterdir()) == sorted([day_file, night_file])
    pred = Predictor(exported_db, EloParams(), mb.DEFAULT_GROUPS)
    team = next(t for t in wj.teams_file(exported_db, pred, active_days=5000, logos_dir=logos).teams if t.team_id == 1)
    assert team.logo == f"logos/{night_file}"            # dark theme
    assert team.logo_light == f"logos/{day_file}"        # light theme

    session.calls.clear()                                    # nothing changed: no requests at all
    assert wj.fetch_logos(exported_db, f, logos, [1]) == (0, False) and session.calls == []

    # rebrand: a new normal logo triggers a fresh team-page lookup (not the cached page); old files go
    exported_db.execute("UPDATE teams SET logo_url = 'https://owcdn.net/img/day2.png' WHERE team_id = 1")
    session.night_src = "//owcdn.net/img/night2.png"
    assert wj.fetch_logos(exported_db, f, logos, [1]) == (2, False)
    assert sorted(p.name for p in logos.iterdir()) == sorted(
        [wj.logo_filename(1, "https://owcdn.net/img/day2.png"), wj.logo_filename(1, "https://owcdn.net/img/night2.png")])


def test_falls_back_to_normal_logo_without_a_night_one(exported_db, tmp_path):
    exported_db.execute("UPDATE teams SET logo_url = 'https://owcdn.net/img/day1.png' WHERE team_id = 1")
    f = Fetcher(cache_dir=tmp_path / "night", delay=0, session=_VlrSession(night_src="/img/vlr/tmp/vlr.png"),
                check_robots=False)
    assert wj.fetch_logos(exported_db, f, tmp_path / "logos", [1]) == (1, False)
    assert [p.name for p in (tmp_path / "logos").iterdir()] == [wj.logo_filename(1, "https://owcdn.net/img/day1.png")]
    pred = Predictor(exported_db, EloParams(), mb.DEFAULT_GROUPS)
    team = next(t for t in wj.teams_file(exported_db, pred, active_days=5000, logos_dir=tmp_path / "logos").teams
                if t.team_id == 1)
    assert team.logo == team.logo_light                       # same file for both themes
