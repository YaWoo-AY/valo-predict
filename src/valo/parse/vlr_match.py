"""Parse a VLR.gg match page into plain Python records.

The parser never raises on a missing section. It records a warning instead,
so one odd page cannot stop a whole event from loading. Matches with warnings
are flagged in the database (matches.parse_warnings) for a manual look.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from bs4 import BeautifulSoup, Tag

from valo.parse.veto import VetoStep, parse_veto, picked_by

# Every warning is "<category>: <detail>", so `report` can count them by category.
# Categories: header, veto-missing, note, pick-mismatch, players-incomplete,
# rounds-missing, score-mismatch.

TEAM_HREF = re.compile(r"/team/(\d+)")
PLAYER_HREF = re.compile(r"/player/(\d+)")
EVENT_HREF = re.compile(r"/event/(\d+)")
WIN_TYPES = {"elim": "elim", "boom": "spike", "defuse": "defuse", "time": "time"}
# Column order of VLR's per-map overview table, after the player and agent cells.
STAT_COLUMNS = ["rating", "acs", "kills", "deaths", "assists", "kd_diff",
                "kast", "adr", "hs_pct", "first_kills", "first_deaths", "fk_diff"]


@dataclass
class PlayerLine:
    player_id: int
    handle: str
    team_tag: str | None
    agent: str | None
    rating: float | None = None
    acs: float | None = None
    kills: int | None = None
    deaths: int | None = None
    assists: int | None = None
    kast: float | None = None
    adr: float | None = None
    hs_pct: float | None = None
    first_kills: int | None = None
    first_deaths: int | None = None


@dataclass
class RoundResult:
    round_no: int
    winner: str | None          # 'a' or 'b'
    winning_side: str | None    # 'attack' / 'defence'
    win_type: str | None


@dataclass
class MapResult:
    map_id: int
    map_name: str
    map_order: int
    score_a: int | None
    score_b: int | None
    winner: str | None              # 'a' / 'b'
    picked_by: str | None = None    # 'a' / 'b' / None (decider or unknown)
    starting_side_a: str | None = None
    rounds: list[RoundResult] = field(default_factory=list)
    players: list[PlayerLine] = field(default_factory=list)


@dataclass
class MatchRecord:
    match_id: int
    event_id: int | None = None
    event_name: str | None = None
    stage: str | None = None
    date: str | None = None
    team_a_id: int | None = None
    team_a_name: str | None = None
    team_a_tag: str | None = None
    team_b_id: int | None = None
    team_b_name: str | None = None
    team_b_tag: str | None = None
    team_a_logo: str | None = None   # absolute image URL, None for VLR's placeholder
    team_b_logo: str | None = None
    best_of: int | None = None
    score_a: int | None = None
    score_b: int | None = None
    status: str = "completed"
    veto: list[VetoStep] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # admin notes, e.g. "Map 3 stats incomplete"
    maps: list[MapResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
def _logo_url(link: Tag) -> str | None:
    """A team's logo from its header link. VLR's generic placeholder (local /img/...) is skipped."""
    img = link.find("img")
    src = (img.get("src") or "").strip() if img else ""
    if src.startswith("//"):
        src = "https:" + src
    return src if src.startswith("https://") and "owcdn.net" in src else None


def _text(node: Tag | None) -> str | None:
    return " ".join(node.get_text(" ", strip=True).split()) if node else None


def _num(s: str | None, kind=float):
    if s is None:
        return None
    s = s.replace("%", "").replace("−", "-").strip()
    if s in {"", "-", "\xa0"}:
        return None
    try:
        return kind(s)
    except ValueError:
        return None


def _parse_header(soup: BeautifulSoup, rec: MatchRecord) -> None:
    event = soup.select_one("a.match-header-event")
    if event:
        if m := EVENT_HREF.search(event.get("href", "")):
            rec.event_id = int(m.group(1))
        series = event.select_one(".match-header-event-series")
        rec.stage = _text(series)
        name_div = event.select_one("div > div")
        rec.event_name = _text(name_div)
    else:
        rec.warnings.append("header: no event link")

    ts = soup.select_one(".match-header-date [data-utc-ts]")
    rec.date = ts["data-utc-ts"].replace(" ", "T") + "Z" if ts and ts.get("data-utc-ts") else None
    if rec.date is None:
        rec.warnings.append("header: no match date")

    links = soup.select(".match-header-vs a.match-header-link")
    if len(links) == 2:
        for side, link in zip(("a", "b"), links):
            m = TEAM_HREF.search(link.get("href", ""))
            setattr(rec, f"team_{side}_id", int(m.group(1)) if m else None)
            setattr(rec, f"team_{side}_name", _text(link.select_one(".wf-title-med")))
            setattr(rec, f"team_{side}_logo", _logo_url(link))
    else:
        rec.warnings.append(f"header: expected 2 team links, found {len(links)}")

    # Score spans sit inside .js-spoiler (older pages) or .sp-hide (current pages).
    score_spans = [s for s in soup.select(".match-header-vs-score span")
                   if any(c in s.get("class", []) for c in
                          ("match-header-vs-score-winner", "match-header-vs-score-loser"))]
    nums = [n for n in (_num(s.get_text(strip=True), int) for s in score_spans) if n is not None]
    if len(nums) == 2:
        rec.score_a, rec.score_b = nums
    elif soup.select_one(".match-header-vs-score"):
        rec.warnings.append("header: no series score")
    for note in soup.select(".match-header-vs-note"):
        if m := re.search(r"Bo(\d)", note.get_text()):
            rec.best_of = int(m.group(1))

    # A page can carry several header notes: admin notes ("Map 3 stats are incomplete
    # due to lobby remake.") and the veto. Use the first one that parses as a veto.
    for note in soup.select(".match-header-note"):
        text = _text(note)
        if not text:
            continue
        if not rec.veto:
            try:
                rec.veto = parse_veto(text)
                continue
            except ValueError:
                pass
        rec.notes.append(text)
    if not rec.veto:
        rec.warnings.append("veto-missing: no veto summary on the page")
    for text in rec.notes:
        rec.warnings.append(f"note: {text}")


# VLR's div-based overview table: data-col name -> PlayerLine field.
OVW_COLUMNS = {"rating2": "rating", "acs": "acs", "kills": "kills", "deaths": "deaths",
               "assists": "assists", "kast": "kast", "adr": "adr", "hsp": "hs_pct",
               "fb": "first_kills", "fd": "first_deaths"}
INT_FIELDS = {"kills", "deaths", "assists", "first_kills", "first_deaths"}


def _parse_players_ovw(table: Tag) -> list[PlayerLine]:
    """Current layout (div.ovw-table with div.ovw-row and data-col cells)."""
    lines = []
    for row in table.select(".ovw-row"):
        if "mod-head" in row.get("class", []):
            continue
        link = row.select_one(".mod-player a[href*='/player/']")
        if not link:
            continue
        agent_img = row.select_one(".mod-agents img")
        line = PlayerLine(
            player_id=int(PLAYER_HREF.search(link["href"]).group(1)),
            handle=_text(link.select_one(".text-of")) or "",
            team_tag=_text(link.select_one(".ge-text-light")),
            agent=(agent_img.get("title") or agent_img.get("alt")) if agent_img else None,
        )
        for col, attr in OVW_COLUMNS.items():
            cell = row.select_one(f'[data-col="{col}"]')
            if cell is None:
                continue
            both = cell.select_one(".mod-both") or cell
            setattr(line, attr, _num(both.get_text(strip=True), int if attr in INT_FIELDS else float))
        lines.append(line)
    return lines


def _parse_players(table: Tag) -> list[PlayerLine]:
    """Older layout (table.wf-table-inset.mod-overview)."""
    lines = []
    for tr in table.select("tr"):
        cell = tr.select_one("td.mod-player")
        link = cell.select_one("a[href*='/player/']") if cell else None
        if not link:
            continue
        pid = PLAYER_HREF.search(link["href"])
        agent_img = tr.select_one("td.mod-agents img")
        line = PlayerLine(
            player_id=int(pid.group(1)),
            handle=_text(link.select_one(".text-of")) or "",
            team_tag=_text(link.select_one(".ge-text-light")),
            agent=(agent_img.get("title") or agent_img.get("alt")) if agent_img else None,
        )
        stats = tr.select("td.mod-stat")
        for col, td in zip(STAT_COLUMNS, stats):
            if not hasattr(line, col):
                continue
            both = td.select_one(".mod-both") or td
            kind = int if col in {"kills", "deaths", "assists", "first_kills", "first_deaths"} else float
            setattr(line, col, _num(both.get_text(strip=True), kind))
        lines.append(line)
    return lines


def _parse_rounds(game: Tag) -> list[RoundResult]:
    rounds = []
    for col in game.select(".vlr-rounds-row-col"):
        num = _num(_text(col.select_one(".rnd-num")), int)
        if num is None:
            continue
        squares = col.select(".rnd-sq")
        winner = side = win_type = None
        for team, sq in zip(("a", "b"), squares):
            classes = sq.get("class", [])
            if "mod-win" in classes:
                winner = team
                side = "attack" if "mod-t" in classes else "defence" if "mod-ct" in classes else None
                img = sq.find("img")
                if img and (src := img.get("src", "")):
                    key = src.rsplit("/", 1)[-1].split(".")[0]
                    win_type = WIN_TYPES.get(key)
        if winner is not None:  # VLR draws empty placeholder columns up to round 24
            rounds.append(RoundResult(num, winner, side, win_type))
    return rounds


def _parse_maps(soup: BeautifulSoup, rec: MatchRecord) -> None:
    games = [g for g in soup.select("div.vm-stats-game") if g.get("data-game-id", "all") != "all"]
    for order, game in enumerate(games, start=1):
        header = game.select_one(".vm-stats-game-header")
        if not header:
            rec.warnings.append(f"header: map {order} has no header")
            continue
        teams = header.select(".team")
        scores = [_num(_text(t.select_one(".score")), int) for t in teams[:2]]
        win_flags = [bool(t.select_one(".score.mod-win")) for t in teams[:2]]
        map_span = header.select_one(".map span")
        name = None
        pick_tag = None
        if map_span:
            picked = map_span.select_one(".picked")
            if picked:
                pick_classes = picked.get("class", [])
                pick_tag = "a" if "mod-1" in pick_classes else "b" if "mod-2" in pick_classes else None
                picked.extract()
            name = map_span.get_text(" ", strip=True)
        try:
            map_id = int(game["data-game-id"])
        except (KeyError, ValueError):
            rec.warnings.append(f"header: map {order} has no game id")
            continue
        result = MapResult(
            map_id=map_id,
            map_name=name or "unknown",
            map_order=order,
            score_a=scores[0] if len(scores) > 0 else None,
            score_b=scores[1] if len(scores) > 1 else None,
            winner="a" if win_flags[:1] == [True] else "b" if win_flags[1:2] == [True] else None,
            picked_by=pick_tag,
        )
        result.rounds = _parse_rounds(game)
        if result.rounds:
            r1 = result.rounds[0]
            if r1.winner and r1.winning_side:
                a_side = r1.winning_side if r1.winner == "a" else ("defence" if r1.winning_side == "attack" else "attack")
                result.starting_side_a = a_side
        else:
            rec.warnings.append(f"rounds-missing: map {order} ({result.map_name})")

        for table in game.select(".ovw-table")[:2]:
            result.players.extend(_parse_players_ovw(table))
        if not result.players:
            for table in game.select("table.wf-table-inset.mod-overview")[:2]:
                result.players.extend(_parse_players(table))
        if len(result.players) != 10:
            rec.warnings.append(f"players-incomplete: map {order} ({result.map_name}) has {len(result.players)} of 10")
        rec.maps.append(result)


def _resolve_tags(rec: MatchRecord) -> None:
    """Work out each team's short tag (used in the veto) from the player tables."""
    for m in rec.maps:
        if len(m.players) == 10:
            rec.team_a_tag = rec.team_a_tag or m.players[0].team_tag
            rec.team_b_tag = rec.team_b_tag or m.players[5].team_tag
    if rec.veto:
        picks = picked_by(rec.veto)
        tag_to_side = {rec.team_a_tag: "a", rec.team_b_tag: "b"}
        for m in rec.maps:
            if m.map_name not in picks:
                continue
            tag = picks[m.map_name]
            side = None if tag is None else tag_to_side.get(tag)
            # The page's PICK marker sits on the map that was actually played, so it
            # wins over the veto text (which VLR sometimes gets wrong). Fall back to
            # the veto only when the page has no marker.
            if m.picked_by is not None:
                if tag is None:
                    rec.warnings.append(f"pick-mismatch: {m.map_name} is a decider in the veto but marked as a pick")
                elif side is not None and side != m.picked_by:
                    rec.warnings.append(f"pick-mismatch: {m.map_name} veto pick ({tag}) disagrees with the page")
            elif side is not None:
                m.picked_by = side
        unknown = {s.team_tag for s in rec.veto if s.team_tag} - set(tag_to_side)
        if unknown:
            rec.warnings.append(f"veto-missing: veto tags {sorted(unknown)} match neither team")


def parse_match(html: str, match_id: int) -> MatchRecord:
    soup = BeautifulSoup(html, "lxml")
    rec = MatchRecord(match_id=match_id)
    _parse_header(soup, rec)
    _parse_maps(soup, rec)
    _resolve_tags(rec)
    if (rec.stage or "").lower().startswith("showmatch"):
        rec.status = "showmatch"
    elif not rec.maps:
        rec.status = "forfeit" if rec.score_a is not None and rec.score_b is not None else "upcoming"
        if rec.status == "upcoming":   # no veto or score yet is normal before a match
            rec.warnings = [w for w in rec.warnings
                            if not w.startswith(("veto-missing:", "header: no series score"))]
    else:
        maps_won = [sum(1 for m in rec.maps if m.winner == t) for t in ("a", "b")]
        if rec.score_a is not None and [rec.score_a, rec.score_b] != maps_won:
            rec.warnings.append(f"score-mismatch: series score {rec.score_a}-{rec.score_b} != map wins {maps_won[0]}-{maps_won[1]}")
    return rec
