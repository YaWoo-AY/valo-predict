"""Write parsed match records into SQLite. Re-loading a match replaces it."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from valo.parse.vlr_match import MatchRecord
from valo.scrape.vlr import match_url


def _upsert_team(conn: sqlite3.Connection, team_id: int | None, name: str | None, tag: str | None) -> None:
    if team_id is None:
        return
    conn.execute(
        """INSERT INTO teams (team_id, name, tag) VALUES (?, ?, ?)
           ON CONFLICT(team_id) DO UPDATE SET
             name = COALESCE(excluded.name, teams.name),
             tag  = COALESCE(excluded.tag, teams.tag)""",
        (team_id, name or f"team-{team_id}", tag),
    )
    for alias in filter(None, (name, tag)):
        conn.execute("INSERT OR IGNORE INTO team_aliases (alias, team_id) VALUES (?, ?)", (alias, team_id))


def _update_logo(conn: sqlite3.Connection, team_id: int | None, url: str | None, date: str | None) -> None:
    """Keep the logo from the team's most recent match, so a rebrand replaces the old logo."""
    if team_id is None or not url:
        return
    seen = date or ""
    conn.execute(
        """UPDATE teams SET logo_url = ?, logo_seen = ?
           WHERE team_id = ? AND (logo_seen IS NULL OR logo_seen <= ?)""",
        (url, seen, team_id, seen),
    )


def load_match(conn: sqlite3.Connection, rec: MatchRecord, event_tier: int | None = None,
               event_region: str | None = None) -> None:
    side_to_team = {"a": rec.team_a_id, "b": rec.team_b_id, None: None}
    other = {"a": "b", "b": "a", None: None}
    tag_to_team = {rec.team_a_tag: rec.team_a_id, rec.team_b_tag: rec.team_b_id}

    with conn:
        if rec.status == "showmatch":
            # All-star / showmatch teams are not real teams: keep them out of the data.
            conn.execute("DELETE FROM matches WHERE match_id = ?", (rec.match_id,))
            return
        if rec.event_id is not None:
            conn.execute(
                """INSERT INTO events (event_id, name, tier, region) VALUES (?, ?, ?, ?)
                   ON CONFLICT(event_id) DO UPDATE SET
                     name   = COALESCE(excluded.name, events.name),
                     tier   = COALESCE(excluded.tier, events.tier),
                     region = COALESCE(excluded.region, events.region)""",
                (rec.event_id, rec.event_name or f"event-{rec.event_id}", event_tier, event_region),
            )
        _upsert_team(conn, rec.team_a_id, rec.team_a_name, rec.team_a_tag)
        _upsert_team(conn, rec.team_b_id, rec.team_b_name, rec.team_b_tag)
        _update_logo(conn, rec.team_a_id, rec.team_a_logo, rec.date)
        _update_logo(conn, rec.team_b_id, rec.team_b_logo, rec.date)

        winner = None
        if rec.score_a is not None and rec.score_b is not None and rec.score_a != rec.score_b:
            winner = rec.team_a_id if rec.score_a > rec.score_b else rec.team_b_id
        first_ban = next((tag_to_team.get(s.team_tag) for s in rec.veto if s.action == "ban"), None)

        conn.execute("DELETE FROM matches WHERE match_id = ?", (rec.match_id,))  # cascades to children
        conn.execute(
            """INSERT INTO matches (match_id, event_id, date, team_a, team_b, best_of, stage,
                                    first_ban_team, score_a, score_b, winner, status,
                                    source_url, parsed_at, parse_warnings, header_notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (rec.match_id, rec.event_id, rec.date, rec.team_a_id, rec.team_b_id, rec.best_of, rec.stage,
             first_ban, rec.score_a, rec.score_b, winner, rec.status, match_url(rec.match_id),
             datetime.now(timezone.utc).isoformat(timespec="seconds"),
             json.dumps(rec.warnings) if rec.warnings else None,
             json.dumps(rec.notes) if rec.notes else None),
        )
        for s in rec.veto:
            conn.execute(
                "INSERT INTO vetoes (match_id, step, team_id, action, map) VALUES (?, ?, ?, ?, ?)",
                (rec.match_id, s.step, tag_to_team.get(s.team_tag), s.action, s.map),
            )
        for m in rec.maps:
            complete = (len(m.players) == 10 and m.score_a is not None and m.score_b is not None
                        and len(m.rounds) == m.score_a + m.score_b)
            conn.execute(
                """INSERT INTO maps (map_id, match_id, map_name, map_order, picked_by, side_chosen_by,
                                     starting_side_a, score_a, score_b, winner, stats_complete)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (m.map_id, rec.match_id, m.map_name, m.map_order,
                 side_to_team[m.picked_by],
                 side_to_team[other[m.picked_by]],  # rule: the non-picking team chooses the side
                 m.starting_side_a, m.score_a, m.score_b, side_to_team[m.winner], int(complete)),
            )
            for r in m.rounds:
                conn.execute(
                    "INSERT INTO rounds (map_id, round_no, winner, winning_side, win_type) VALUES (?, ?, ?, ?, ?)",
                    (m.map_id, r.round_no, side_to_team[r.winner], r.winning_side, r.win_type),
                )
            for p in m.players:
                conn.execute(
                    """INSERT INTO players (player_id, handle) VALUES (?, ?)
                       ON CONFLICT(player_id) DO UPDATE SET handle = excluded.handle""",
                    (p.player_id, p.handle),
                )
                conn.execute(
                    """INSERT OR REPLACE INTO player_map_stats
                       (map_id, player_id, team_id, agent, rating, acs, kills, deaths, assists,
                        kast, adr, hs_pct, first_kills, first_deaths)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (m.map_id, p.player_id, tag_to_team.get(p.team_tag), p.agent, p.rating, p.acs,
                     p.kills, p.deaths, p.assists, p.kast, p.adr, p.hs_pct, p.first_kills, p.first_deaths),
                )
