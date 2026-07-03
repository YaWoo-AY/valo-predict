from __future__ import annotations

from pathlib import Path

import pytest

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
