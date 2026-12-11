"""Write the website's JSON files from the database and the current model.

Every file is validated against its schema before anything is written, and files are written
atomically (temp file, then rename), so the site never reads a half-written file.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections import defaultdict
from pathlib import Path

from valo.dates import date_from_day, from_now, now_iso, to_day
from valo.evaluate.backtest import split_of
from valo.evaluate.metrics import COIN_FLIP, calibration, log_loss_one, summarise
from valo.export import schemas as S
from valo.predict import Predictor

RELIABLE_MAPS = 40
STATS_DAYS = 180          # player stats window, counted back from the latest data
LOGO_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".svg")


def _brief(conn: sqlite3.Connection, team_id: int) -> S.TeamBrief:
    name, tag, region = conn.execute("SELECT name, tag, region FROM teams WHERE team_id = ?", (team_id,)).fetchone()
    return S.TeamBrief(team_id=team_id, name=name, tag=tag, region=region)


def _scores(dist: dict) -> list[S.ScoreProb]:
    """{(a, b): p} or {"a-b": p} -> list ordered A's best result first."""
    items = [((int(k.split("-")[0]), int(k.split("-")[1])) if isinstance(k, str) else k, float(v))
             for k, v in dist.items()]
    items.sort(key=lambda kv: (-(kv[0][0] - kv[0][1]), -kv[0][0]))
    return [S.ScoreProb(score=f"{a}-{b}", p=p) for (a, b), p in items]


# ---- predictions.json ----------------------------------------------------------------
def build_prediction(conn: sqlite3.Connection, pred: Predictor, team_a: int, team_b: int, best_of: int, date: str,
                     match_id: int | None = None, event: str | None = None, stage: str | None = None,
                     fmt: str | None = None, mock: bool = False) -> S.Prediction:
    r = pred.predict(team_a, team_b, best_of, date=date, fmt=fmt)
    return S.Prediction(
        match_id=match_id, date=date, event=event, stage=stage, best_of=best_of, veto_format=r["format"],
        team_a=_brief(conn, team_a), team_b=_brief(conn, team_b), p_a_win=float(r["p_win"]),
        scores=_scores(r["scores"]), map_pool=r["pool"],
        maps=[S.MapOutlook(map=mp, **{k: float(v) for k, v in m.items()})
              for mp, m in sorted(r["maps"].items(), key=lambda kv: -kv[1]["p_selected"])],
        reasons=[S.Reason(team_id=team_a if x["team"] == r["team_a"].name else team_b, factor=x["factor"],
                          feature=x["feature"], log_odds=float(x["log_odds"])) for x in r["reasons"]],
        locked_at=now_iso(), mock=mock)


def predictions_file(conn: sqlite3.Connection, pred: Predictor, mock_upcoming: int = 0) -> S.PredictionsFile:
    """Upcoming matches as they were LOCKED (python -m valo lock / daily), so the site shows
    exactly the prediction that will be scored. Unlocked matches are not shown."""
    from valo.live import pending
    now = now_iso()
    out = [S.Prediction.model_validate(p) for p in pending(conn)]
    if mock_upcoming:
        out += mock_predictions(conn, pred, mock_upcoming)
    return S.PredictionsFile(generated_at=now, predictions=out)


def mock_predictions(conn: sqlite3.Connection, pred: Predictor, n: int) -> list[S.Prediction]:
    """Hypothetical matchups between active top teams, clearly flagged mock=True."""
    cutoff = pred.data_cutoff or now_iso()
    active = [t for (t,) in conn.execute(
        "SELECT DISTINCT team_id FROM teams t JOIN tier1_matches m ON t.team_id IN (m.team_a, m.team_b) WHERE m.date >= ?",
        (f"{int(cutoff[:4]) - 1}{cutoff[4:]}",))]
    ranked = sorted(active, key=lambda t: -pred.state.elo.rating.get(t, 0.0))[: 2 * n]
    out = []
    for i in range(0, len(ranked) - 1, 2):
        a, b = ranked[i], ranked[i + 1]
        day = from_now(1 + i // 2)
        bo = 5 if i == 0 else 3
        out.append(build_prediction(conn, pred, a, b, bo, day, None, "Mock matchup (site development)",
                                    "Hypothetical", mock=True))
    return out


# ---- results.json ------------------------------------------------------------------------
def live_results(conn: sqlite3.Connection) -> list[S.Result]:
    """Settled live predictions (void locks are left out; metrics counts them)."""
    from valo.live import settled
    out = []
    for s in settled(conn):
        if s.a_won is None:
            continue
        p = s.prediction
        out.append(S.Result(
            match_id=s.match_id, date=p["date"], event=p.get("event"), stage=p.get("stage"), best_of=p["best_of"],
            team_a=S.TeamBrief(**p["team_a"]), team_b=S.TeamBrief(**p["team_b"]),
            p_a_win=s.p_a_win, p_a_win_elo=s.p_a_win_elo,
            predicted_scores=[S.ScoreProb(**x) for x in p["scores"]],   # pre-veto: the locked distribution
            score=s.score, winner_id=s.winner_id, favourite_won=(s.p_a_win >= 0.5) == bool(s.a_won),
            log_loss=round(log_loss_one(s.p_a_win, s.a_won), 5), period="live", source="live"))
    return out


def results_file(conn: sqlite3.Connection, model: str = "map_lr") -> S.ResultsFile:
    elo = dict(conn.execute("SELECT match_id, p_pre FROM bt_series_predictions WHERE model = 'elo'"))
    rows = conn.execute(
        """SELECT s.match_id, s.date, e.name, m.stage, s.best_of, s.team_a, s.team_b, s.p_pre, s.score_dist,
                  s.a_won, s.split, m.score_a, m.score_b, m.winner
           FROM bt_series_predictions s JOIN matches m USING (match_id) LEFT JOIN events e ON e.event_id = m.event_id
           WHERE s.model = ? AND s.split IN ('valid', 'test') ORDER BY s.date DESC""", (model,)).fetchall()
    briefs: dict[int, S.TeamBrief] = {}

    def brief(t):
        if t not in briefs:
            briefs[t] = _brief(conn, t)
        return briefs[t]

    out = []
    for (mid, date, event, stage, bo, a, b, p, dist, a_won, split, sa, sb, winner) in rows:
        out.append(S.Result(
            match_id=mid, date=date, event=event, stage=stage, best_of=bo, team_a=brief(a), team_b=brief(b),
            p_a_win=p, p_a_win_elo=elo.get(mid), predicted_scores=_scores(json.loads(dist)),
            score=f"{sa}-{sb}", winner_id=winner, favourite_won=(p >= 0.5) == bool(a_won),
            log_loss=round(log_loss_one(p, a_won), 5), period=split, source="backtest"))
    return S.ResultsFile(generated_at=now_iso(), results=live_results(conn) + out)


# ---- teams.json ------------------------------------------------------------------------------
def rating_histories(pred: Predictor) -> dict[int, list[S.RatingPoint]]:
    """Month-end Elo rating per team, as recorded during the predictor's walk through history."""
    return {t: [S.RatingPoint(date=f"{mon}-01", rating=round(r, 1)) for mon, r in sorted(pts.items())]
            for t, pts in pred.month_end_ratings.items()}


def _since(day: float, days: float) -> str:
    return date_from_day(day - days)


ACTIVE_DAYS = 400   # a team counts as active with a tier 1 match in this many days before the latest data


def active_teams(conn: sqlite3.Connection, since: str) -> list[tuple]:
    """Teams with a completed tier 1 match on or after `since`: (team_id, name, tag, region, last date)."""
    return conn.execute(
        """SELECT t.team_id, t.name, t.tag, t.region, MAX(m.date) FROM teams t
           JOIN tier1_matches m ON t.team_id IN (m.team_a, m.team_b) AND m.status = 'completed'
           GROUP BY t.team_id HAVING MAX(m.date) >= ?""", (since,)).fetchall()


def active_team_ids(conn: sqlite3.Connection) -> list[int]:
    """Teams active relative to the latest completed tier 1 match (the teams the site lists)."""
    latest = conn.execute("SELECT MAX(date) FROM tier1_matches WHERE status = 'completed'").fetchone()[0]
    return [t[0] for t in active_teams(conn, _since(to_day(latest), ACTIVE_DAYS))] if latest else []


# ---- logos ------------------------------------------------------------------------------------------
def logos_dir_for(data_dir: Path) -> Path:
    """Logos live next to the data folder: web/public/data -> web/public/logos."""
    return Path(data_dir).parent / "logos"


def logo_filename(team_id: int, url: str) -> str:
    """Includes a hash of the source URL, so a rebrand gets a new file (and browsers don't cache the old one)."""
    ext = Path(url.split("?")[0]).suffix.lower()
    return f"{team_id}-{hashlib.sha1(url.encode()).hexdigest()[:8]}{ext if ext in LOGO_EXTS else '.png'}"


def night_fetcher():
    """A fetcher that browses VLR with its night mode on, so team pages carry the dark-mode logos."""
    from valo import config
    from valo.scrape.fetch import Fetcher
    return Fetcher(cache_dir=config.NIGHT_HTML_DIR, cookies=config.VLR_NIGHT_COOKIES)


def fetch_logos(conn: sqlite3.Connection, fetcher, logos_dir: Path, team_ids, night: bool = True) -> tuple[int, bool]:
    """Download missing logos for these teams; remove a team's older logo files. Returns (new, blocked).

    Each team gets its normal logo (for the site's light theme) and, with `night`, VLR's dark-mode logo
    (for the dark theme), found by reading the team's page once with VLR's night mode on (see
    night_fetcher). The page is read again only when the team's normal logo changes, i.e. after a rebrand."""
    from valo.scrape.fetch import BlockedError
    from valo.scrape.vlr import parse_team_logo, team_url
    logos_dir = Path(logos_dir)
    team_ids = list(team_ids)
    if not team_ids:
        return 0, False
    new = 0
    rows = conn.execute(
        f"SELECT team_id, logo_url, logo_night_url, logo_night_for FROM teams WHERE logo_url IS NOT NULL "
        f"AND team_id IN ({','.join('?' * len(team_ids))})", team_ids).fetchall()
    for team_id, url, night_url, night_for in rows:
        try:
            if night and night_for != url:
                html = fetcher.get(team_url(team_id), refresh=night_for is not None)
                night_url = parse_team_logo(html)
                with conn:
                    conn.execute("UPDATE teams SET logo_night_url = ?, logo_night_for = ? WHERE team_id = ?",
                                 (night_url, url, team_id))
            # Both versions: the normal one for the light theme, the night one for the dark theme.
            keep = {logo_filename(team_id, u) for u in {url, night_url} if u}
            for u in {url, night_url}:
                if u and not (logos_dir / logo_filename(team_id, u)).exists():
                    fetcher.download(u, logos_dir / logo_filename(team_id, u))
                    new += 1
        except BlockedError:
            return new, True
        except Exception as exc:          # one broken page or image must not stop the run
            print(f"  logo for team {team_id} failed: {exc}")
            continue
        for old in logos_dir.glob(f"{team_id}-*"):
            if old.name not in keep:
                old.unlink()
    return new, False


def _logo_path(logos_dir: Path | None, team_id: int, url: str | None) -> str | None:
    if logos_dir is None or not url:
        return None
    name = logo_filename(team_id, url)
    return f"logos/{name}" if (Path(logos_dir) / name).exists() else None


# ---- player stats -----------------------------------------------------------------------------------
def player_stats(conn: sqlite3.Connection, since: str, rosters: dict[int, set[int]]) -> dict[int, list[S.PlayerStats]]:
    """Per team: every player's tier 1 stats for that team since `since`, best rating first.
    Players outside the last known lineup are kept only with at least 3 maps (regular subs)."""
    handles = dict(conn.execute("SELECT player_id, handle FROM players"))
    agents: dict[tuple[int, int], list[str]] = defaultdict(list)
    for player, team, agent, _ in conn.execute(
            """SELECT s.player_id, s.team_id, s.agent, COUNT(*) AS n FROM player_map_stats s
               JOIN maps mp ON mp.map_id = s.map_id JOIN tier1_matches m ON m.match_id = mp.match_id
               WHERE m.status = 'completed' AND m.date >= ? AND s.rating IS NOT NULL AND s.agent IS NOT NULL
               GROUP BY s.player_id, s.team_id, s.agent ORDER BY n DESC, s.agent""", (since,)):
        if len(agents[(player, team)]) < 3:
            agents[(player, team)].append(agent)
    out: dict[int, list[S.PlayerStats]] = defaultdict(list)
    for (player, team, n, rating, acs, k, d, a, kast, adr, hs, fk, fd) in conn.execute(
            """SELECT s.player_id, s.team_id, COUNT(*), AVG(s.rating), AVG(s.acs),
                      SUM(s.kills), SUM(s.deaths), SUM(s.assists), AVG(s.kast), AVG(s.adr), AVG(s.hs_pct),
                      SUM(s.first_kills), SUM(s.first_deaths)
               FROM player_map_stats s
               JOIN maps mp ON mp.map_id = s.map_id JOIN tier1_matches m ON m.match_id = mp.match_id
               WHERE m.status = 'completed' AND m.date >= ? AND s.rating IS NOT NULL
               GROUP BY s.player_id, s.team_id""", (since,)):
        in_roster = player in rosters.get(team, set())
        if not in_roster and n < 3:
            continue
        r1 = lambda x: None if x is None else round(x, 1)
        out[team].append(S.PlayerStats(
            player_id=player, handle=handles.get(player, str(player)), in_roster=in_roster, maps=n,
            rating=round(rating, 2), acs=round(acs or 0, 1), kills=k or 0, deaths=d or 0, assists=a or 0,
            kd=round((k or 0) / d, 2) if d else float(k or 0), kast=r1(kast), adr=r1(adr), hs_pct=r1(hs),
            first_kills=fk or 0, first_deaths=fd or 0, agents=agents.get((player, team), [])))
    for rows in out.values():
        rows.sort(key=lambda p: (not p.in_roster, -p.rating))
    return out


# ---- teams.json -------------------------------------------------------------------------------------
def teams_file(conn: sqlite3.Connection, pred: Predictor, active_days: int = ACTIVE_DAYS,
               logos_dir: Path | None = None, stats_days: int = STATS_DAYS) -> S.TeamsFile:
    st, cfg = pred.state, pred.builder.cfg
    cutoff = pred.data_cutoff or now_iso()
    day = to_day(cutoff)
    teams = active_teams(conn, _since(day, active_days))
    histories = rating_histories(pred)
    handles = dict(conn.execute("SELECT player_id, handle FROM players"))
    # Dark theme: VLR's dark-mode logo when there is one (see fetch_logos); light theme: the normal logo.
    logo_urls = {t: (night or normal, normal) for t, normal, night in
                 conn.execute("SELECT team_id, logo_url, logo_night_url FROM teams")}
    ratings = {t[0]: st.elo.rating.get(t[0], 1500.0) for t in teams}
    rank = {t: i + 1 for i, t in enumerate(sorted(ratings, key=lambda t: -ratings[t]))}
    stats_since = _since(day, stats_days)
    rosters = {t[0]: set(st.last_lineup.get(t[0], [])) for t in teams}
    stats = player_stats(conn, stats_since, rosters)
    out = []
    for team_id, name, tag, region, last in teams:
        night_url, day_url = logo_urls.get(team_id, (None, None))
        logo = _logo_path(logos_dir, team_id, night_url)
        logo_light = _logo_path(logos_dir, team_id, day_url)
        overall = st.team_all[team_id].rate(day, cfg.half_life, 0.5, cfg.map_prior_strength)
        pool = [S.MapStrength(map=mp, maps_played=round(st.team_map[(team_id, mp)].count(day, cfg.half_life), 2),
                              win_rate=round(st.team_map[(team_id, mp)].rate(day, cfg.half_life, overall,
                                                                            cfg.map_prior_strength), 4))
                for mp in pred.current_pool]
        form = []
        for mid, date, a, b, sa, sb, winner in conn.execute(
                """SELECT match_id, date, team_a, team_b, score_a, score_b, winner FROM tier1_matches
                   WHERE status = 'completed' AND ? IN (team_a, team_b) ORDER BY date DESC LIMIT 10""", (team_id,)):
            us_a = a == team_id
            form.append(S.FormEntry(match_id=mid, date=date, opponent_id=b if us_a else a, won=winner == team_id,
                                    score=f"{sa}-{sb}" if us_a else f"{sb}-{sa}"))
        played = st.elo.maps_played.get(team_id, 0)
        out.append(S.Team(
            team_id=team_id, name=name, tag=tag, region=region, rating=round(ratings[team_id], 1),
            rating_rank=rank[team_id], maps_played=played, reliable=played >= RELIABLE_MAPS, last_played=last,
            rating_history=histories.get(team_id, []), map_pool=pool,
            roster=[S.Player(player_id=p, handle=handles.get(p, str(p))) for p in sorted(rosters[team_id])],
            recent_form=form, logo=logo,
            logo_light=logo_light,
            players=stats.get(team_id, [])))
    out.sort(key=lambda t: t.rating_rank)
    return S.TeamsFile(generated_at=now_iso(), stats_since=stats_since, teams=out)


# ---- metrics.json ---------------------------------------------------------------------------------
def metrics_file(conn: sqlite3.Connection, model: str = "map_lr") -> S.MetricsFile:
    def series(mdl):
        return {r[0]: (r[1], r[2], r[3], r[4]) for r in conn.execute(
            "SELECT match_id, p_pre, a_won, split, date FROM bt_series_predictions WHERE model = ?", (mdl,))}

    def maps(mdl):
        return {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
            "SELECT map_id, p_a, a_won, split FROM bt_map_predictions WHERE model = ?", (mdl,))}

    ms, es, mm, em = series(model), series("elo"), maps(model), maps("elo")
    periods = []
    for period in ("valid", "test"):
        ids = [i for i, v in ms.items() if v[2] == period and i in es]
        mids = [i for i, v in mm.items() if v[2] == period and i in em]
        if not ids:
            continue
        periods.append(S.PeriodMetrics(
            period=period, spent=period == "test",
            model_series=S.Summary(**summarise([ms[i][0] for i in ids], [ms[i][1] for i in ids])),
            elo_series=S.Summary(**summarise([es[i][0] for i in ids], [es[i][1] for i in ids])),
            model_map=S.Summary(**summarise([mm[i][0] for i in mids], [mm[i][1] for i in mids])),
            elo_map=S.Summary(**summarise([em[i][0] for i in mids], [em[i][1] for i in mids]))))

    by_month: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for i, (p, y, split, date) in ms.items():
        if split in ("valid", "test") and i in es:
            by_month[date[:7]].append((log_loss_one(p, y), log_loss_one(es[i][0], y)))
    months = sorted(by_month)
    monthly = []
    for k, mon in enumerate(months):
        window = [x for m2 in months[max(0, k - 2): k + 1] for x in by_month[m2]]
        monthly.append(S.MonthPoint(
            month=mon, n_series=len(by_month[mon]),
            log_loss_model=round(sum(a for a, _ in by_month[mon]) / len(by_month[mon]), 5),
            log_loss_elo=round(sum(b for _, b in by_month[mon]) / len(by_month[mon]), 5),
            rolling_log_loss_model=round(sum(a for a, _ in window) / len(window), 5),
            rolling_log_loss_elo=round(sum(b for _, b in window) / len(window), 5)))

    scored = [(p, y) for i, (p, y, split, _) in ms.items() if split in ("valid", "test")]
    fav = [(p if p >= 0.5 else 1 - p, y if p >= 0.5 else 1 - y) for p, y in scored]
    cal = [S.CalibrationBucket(**b) for b in calibration([p for p, _ in fav], [y for _, y in fav])]

    disagree = [(ms[i][0], es[i][0], ms[i][1]) for i in ms if i in es and ms[i][2] in ("valid", "test")
                and (ms[i][0] >= 0.5) != (es[i][0] >= 0.5)]
    record = {"series_where_favourites_differ": len(disagree),
              "model_right": sum((p >= 0.5) == bool(y) for p, _, y in disagree),
              "elo_right": sum((q >= 0.5) == bool(y) for _, q, y in disagree)}
    return S.MetricsFile(generated_at=now_iso(), coin_flip_log_loss=round(COIN_FLIP, 5), periods=periods,
                         monthly=monthly, calibration_series=cal, record_vs_elo=record, live=live_metrics(conn),
                         gain_vs_elo=gain_intervals(conn, model))


def gain_intervals(conn: sqlite3.Connection, model: str = "map_lr") -> list[S.GainInterval]:
    """The series gain over Elo with event-bootstrap intervals: backtest periods, then live once settled."""
    from valo.evaluate.significance import backtest_gains, live_gain
    gains = backtest_gains(conn, model) + [g for g in [live_gain(conn)] if g]
    # An interval needs at least two events to resample (early in the live season there may be one).
    return [S.GainInterval(period=g.period, n_series=g.n_series, n_events=g.n_events, gain=round(g.gain, 5),
                           paired_se=round(g.paired_se, 5), ci_low=round(g.ci_low, 5), ci_high=round(g.ci_high, 5),
                           share_below_zero=round(g.share_below_zero, 4), series_for_2se=g.series_for_2se)
            for g in gains if g.n_events > 1]


def live_metrics(conn: sqlite3.Connection) -> S.LiveMetrics | None:
    from valo.live import pending, settled
    done = settled(conn)
    waiting = len(pending(conn))
    if not done and not waiting:
        return None
    scored = [s for s in done if s.a_won is not None]
    first = conn.execute("SELECT MIN(locked_at) FROM live_predictions").fetchone()[0]
    return S.LiveMetrics(
        n=len(scored), void=len(done) - len(scored), pending=waiting, since=first,
        model=S.Summary(**summarise([s.p_a_win for s in scored], [s.a_won for s in scored])) if scored else None,
        elo=S.Summary(**summarise([s.p_a_win_elo for s in scored], [s.a_won for s in scored])) if scored else None)


# ---- meta.json ----------------------------------------------------------------------------------
def meta_file(conn: sqlite3.Connection, pred: Predictor, model_version: str, frozen: list[str],
              counts: dict[str, int]) -> S.Meta:
    return S.Meta(
        generated_at=now_iso(), model_version=model_version, frozen_versions=frozen, data_cutoff=pred.data_cutoff,
        counts=counts,
        periods={"valid": "2025-01-01 to 2025-06-30", "test": "2025-07-01 to 2026-12-31 (spent)",
                 "holdout": "2027-01-01 onward"},
        notes=["results.json holds walk-forward backtest predictions: each made using only earlier matches, "
               "but not published in advance. Live predictions (source='live') start once predictions are "
               "locked before matches.",
               "The test period is 'spent': it was examined while diagnosing errors, so treat it as optimistic."])


# ---- write everything ----------------------------------------------------------------------------
def write_all(out_dir: Path, files: dict[str, S._Base]) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    # Validate every file first (a round trip through the schema), then write them all.
    payloads = {}
    for name, obj in files.items():
        model = S.FILES[name]
        # Compact (no indentation): the files are committed daily, so size matters.
        payloads[name] = model.model_validate(obj.model_dump()).model_dump_json()
    written = []
    for name, text in payloads.items():
        path = out_dir / name
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
        written.append(path)
    return written


def write_schemas(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, model in S.FILES.items():
        path = out_dir / name.replace(".json", ".schema.json")
        path.write_text(json.dumps(model.model_json_schema(), indent=1), encoding="utf-8")
        paths.append(path)
    return paths


def split_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts = defaultdict(int)
    for (date,) in conn.execute("SELECT date FROM tier1_matches WHERE status = 'completed'"):
        counts[split_of(date)] += 1
    return dict(counts)
