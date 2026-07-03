"""Sanity checks on real VLR.gg pages saved with `python -m valo save-fixture <match_id>`.

These are the tests that prove the selectors match the live site. They are skipped
until you save at least one page. Save a few: a Bo3, a Bo5 and an older 2023 match.
"""
from pathlib import Path

import pytest

from valo.parse.vlr_match import parse_match

REAL = sorted((Path(__file__).parent / "fixtures" / "real").glob("*.html"))


@pytest.mark.skipif(not REAL, reason="no real fixtures saved yet")
@pytest.mark.parametrize("path", REAL, ids=[p.stem for p in REAL])
def test_real_page_is_consistent(path):
    rec = parse_match(path.read_text(encoding="utf-8"), int(path.stem))
    assert rec.team_a_id and rec.team_b_id, "team links not found: header selectors changed?"
    assert rec.best_of in (1, 3, 5)
    assert rec.score_a is not None and rec.score_b is not None, "series score not found"
    assert rec.veto, "veto summary not parsed"
    assert rec.team_a_tag and rec.team_b_tag, "team tags not found in player rows"
    assert "  " not in (rec.stage or ""), "stage text not normalised"
    assert rec.maps, "no maps parsed: .vm-stats-game selector changed?"
    for m in rec.maps:
        assert m.map_name != "unknown"
        assert m.winner in ("a", "b")
        assert len(m.players) == 10, f"{m.map_name}: player table selectors changed?"
        assert m.starting_side_a in ("attack", "defence")
        assert len(m.rounds) == m.score_a + m.score_b, f"{m.map_name}: round count != score"
        assert sum(r.winner == "a" for r in m.rounds) == m.score_a, f"{m.map_name}: round winners != score"
        assert all(p.acs is not None and p.kills is not None for p in m.players)
    picks = [m.picked_by for m in rec.maps]
    assert picks.count(None) <= 1, "more than one map without a picker"
    assert not [w for w in rec.warnings if "series score" in w]
