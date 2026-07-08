"""Real VLR.gg pages that once broke or confused the parser."""
import sqlite3
from pathlib import Path

import pytest

from valo.db import init_db
from valo.load import load_match
from valo.parse.vlr_match import parse_match

EDGE = Path(__file__).parent / "fixtures" / "edge"


def _parse(match_id: int):
    return parse_match((EDGE / f"{match_id}.html").read_text(encoding="utf-8"), match_id)


def test_admin_note_before_veto_keeps_the_veto():
    # Page has "Map 3 stats are partially unavailable..." and then the real veto.
    rec = _parse(724620)
    assert len(rec.veto) == 7 and rec.veto[-1].action == "decider"
    assert rec.notes == ["Map 3 stats are partially unavailable due to external issues."]
    assert [m.picked_by for m in rec.maps] == ["b", "a", None]
    assert not any(w.startswith("veto-missing") for w in rec.warnings)


def test_page_pick_marker_beats_wrong_veto_text():
    # VLR's veto says "GX pick Abyss ... Ascent remains", but Ascent was played as GX's pick.
    rec = _parse(511577)
    assert rec.maps[0].map_name == "Ascent" and rec.maps[0].picked_by == "a"
    assert any(w.startswith("pick-mismatch:") for w in rec.warnings)


def test_showmatch_is_marked_and_not_loaded():
    rec = _parse(450589)
    assert rec.status == "showmatch"
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    load_match(conn, rec)
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0] == 0


def test_note_only_page_has_no_veto_but_keeps_maps():
    rec = _parse(222369)  # "Map Veto & VOD Unavaliable"
    assert rec.veto == [] and rec.notes == ["Map Veto & VOD Unavaliable"]
    assert len(rec.maps) == 2 and all(len(m.players) == 10 for m in rec.maps)


@pytest.mark.parametrize("match_id", [724620, 511577, 222369])
def test_stats_complete_flag(match_id):
    rec = _parse(match_id)
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    load_match(conn, rec)
    flags = [r[0] for r in conn.execute("SELECT stats_complete FROM maps ORDER BY map_order")]
    assert flags == [1] * len(rec.maps)


def test_migration_adds_columns_to_an_old_database(tmp_path):
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    # The schema as first released: same tables, without the two newer columns.
    from valo.db import SCHEMA_PATH
    old = (SCHEMA_PATH.read_text(encoding="utf-8")
           .replace("parse_warnings TEXT,", "parse_warnings TEXT")
           .replace("header_notes   TEXT", "")
           .replace("winner          INTEGER REFERENCES teams(team_id),\n    stats_complete",
                    "winner          INTEGER REFERENCES teams(team_id)\n    --"))
    conn.executescript(old)
    assert "stats_complete" not in {r[1] for r in conn.execute("PRAGMA table_info(maps)")}
    init_db(conn)
    assert "header_notes" in {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
    assert "stats_complete" in {r[1] for r in conn.execute("PRAGMA table_info(maps)")}
