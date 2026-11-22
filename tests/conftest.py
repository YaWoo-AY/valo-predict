from __future__ import annotations

from pathlib import Path

import sqlite3

import pytest

from valo.db import init_db

FIXTURES = Path(__file__).parent / "fixtures"


def _player_row(pid: int, handle: str, tag: str, agent: str, kills: int) -> str:
    stats = ["1.10", "230", str(kills), "15", "6", "+3", "74%", "150", "25%", "3", "2", "+1"]
    cells = "".join(
        f'<td class="mod-stat"><span class="stats-sq"><span class="side mod-side mod-both">{v}</span>'
        f'<span class="side mod-side mod-t">0</span></span></td>' for v in stats
    )
    return (f'<tr><td class="mod-player"><div><a href="/player/{pid}/{handle.lower()}">'
            f'<div class="text-of">{handle}</div><div class="ge-text-light">{tag}</div></a></div></td>'
            f'<td class="mod-agents"><div><span class="stats-sq mod-agent small">'
            f'<img src="/img/vlr/game/agents/{agent.lower()}.png" alt="{agent.lower()}" title="{agent}"></span></div></td>'
            f'{cells}</tr>')


def _rounds(results: list[tuple[str, str, str]]) -> str:
    """results: (winner 'a'/'b', side 't'/'ct', win type) per round."""
    cols = []
    for i, (w, side, wt) in enumerate(results, start=1):
        win = f'<div class="rnd-sq mod-win mod-{side}"><img src="/img/vlr/game/round/{wt}.webp"></div>'
        lose = '<div class="rnd-sq"></div>'
        squares = win + lose if w == "a" else lose + win
        cols.append(f'<div class="vlr-rounds-row-col"><div class="rnd-num">{i}</div>{squares}</div>')
    return f'<div class="vlr-rounds"><div class="vlr-rounds-row">{"".join(cols)}</div></div>'


def _map(game_id: int, name: str, pick_mod: str | None, sa: int, sb: int,
         rounds: list[tuple[str, str, str]]) -> str:
    pick = f' <span class="picked {pick_mod} color-sq">PICK</span>' if pick_mod else ""
    a_win, b_win = (" mod-win", "") if sa > sb else ("", " mod-win")
    alp = "".join(_player_row(100 + i, f"Alp{i}", "ALP", "Jett", 15 + i) for i in range(5))
    brv = "".join(_player_row(200 + i, f"Brv{i}", "BRV", "Omen", 12 + i) for i in range(5))
    return f"""
<div class="vm-stats-game" data-game-id="{game_id}">
  <div class="vm-stats-game-header">
    <div class="team"><div class="score{a_win}">{sa}</div><div class="team-name">Alpha Esports</div></div>
    <div class="map"><div><span style="position: relative;">{name}{pick}</span></div></div>
    <div class="team mod-right"><div class="score{b_win}">{sb}</div><div class="team-name">Bravo Gaming</div></div>
  </div>
  <table class="wf-table-inset mod-overview"><tbody>{alp}</tbody></table>
  <table class="wf-table-inset mod-overview"><tbody>{brv}</tbody></table>
  {_rounds(rounds)}
</div>"""


@pytest.fixture
def synthetic_html() -> str:
    base = (FIXTURES / "synthetic_match.html").read_text(encoding="utf-8")
    maps = "".join([
        # Ascent: ALP picked; ALP wins round 1 on defence -> ALP started on defence.
        _map(5001, "Ascent", "mod-1", 13, 9, [("a", "ct", "elim"), ("b", "t", "boom"), ("a", "ct", "defuse")]),
        # Lotus: BRV picked; BRV wins round 1 on attack -> ALP started on defence.
        _map(5002, "Lotus", "mod-2", 10, 13, [("b", "t", "boom"), ("a", "ct", "time")]),
        # Haven: decider; ALP wins round 1 on attack -> ALP started on attack.
        _map(5003, "Haven", None, 13, 11, [("a", "t", "elim")]),
    ])
    return base.replace("<!-- MAP_TEMPLATE -->", maps)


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


@pytest.fixture
def exported_db(league_db):
    from valo.evaluate import map_backtest as mb
    from valo.evaluate.backtest import load_dataset, run as elo_run, save as elo_save
    from valo.ratings.elo import EloParams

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
