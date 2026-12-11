import json
import sqlite3

import pytest

from valo.evaluate import map_backtest as mb
from valo.export import schemas as S
from valo.export import write_json as wj
from valo.live import lock_upcoming, pending, settled, to_be_locked
from valo.predict import Predictor
from valo.ratings.elo import EloParams

NOW = "2026-01-01T00:00:00Z"


def _upcoming(conn, mid=900, date="2026-01-05T10:00:00Z", a=1, b=2, bo=3):
    conn.execute("""INSERT INTO matches (match_id, event_id, date, team_a, team_b, best_of, status)
                    VALUES (?, 1, ?, ?, ?, ?, 'upcoming')""", (mid, date, a, b, bo))
    conn.commit()


def _finish(conn, mid=900, a=1, b=2, sa=2, sb=1):
    winner = a if sa > sb else b
    conn.execute("DELETE FROM matches WHERE match_id = ?", (mid,))
    conn.execute("""INSERT INTO matches (match_id, event_id, date, team_a, team_b, best_of, score_a, score_b, winner)
                    VALUES (?, 1, '2026-01-05T10:00:00Z', ?, ?, 3, ?, ?, ?)""", (mid, a, b, sa, sb, winner))
    conn.commit()


@pytest.fixture
def pred(exported_db):
    return Predictor(exported_db, EloParams(), mb.DEFAULT_GROUPS)


def test_lock_once_and_only_future_matches_with_known_teams(exported_db, pred):
    _upcoming(exported_db, 900, "2026-01-05T10:00:00Z")
    _upcoming(exported_db, 901, "2025-12-30T10:00:00Z")            # already started: never locked
    _upcoming(exported_db, 902, "2026-03-01T10:00:00Z")            # beyond the 14-day horizon (for now)
    assert lock_upcoming(exported_db, pred, "v3", now=NOW) == [900]
    assert lock_upcoming(exported_db, pred, "v3", now=NOW) == []       # first lock counts; no duplicates
    assert [r[0] for r in to_be_locked(exported_db, "2026-02-20T00:00:00Z")] == [902]
    row = exported_db.execute("SELECT model_version, locked_at, p_a_win, p_a_win_elo, prediction FROM live_predictions").fetchone()
    assert row[0] == "v3" and row[1] == NOW and 0 < row[2] < 1 and 0 < row[3] < 1
    assert json.loads(row[4])["match_id"] == 900


def test_locked_predictions_cannot_change(exported_db, pred):
    _upcoming(exported_db)
    lock_upcoming(exported_db, pred, "v3", now=NOW)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        exported_db.execute("UPDATE live_predictions SET p_a_win = 0.99")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        exported_db.execute("DELETE FROM live_predictions")


def test_settle_scores_from_the_locked_side(exported_db, pred):
    _upcoming(exported_db)
    lock_upcoming(exported_db, pred, "v3", now=NOW)
    assert len(pending(exported_db)) == 1
    _finish(exported_db, a=2, b=1, sa=2, sb=0)                     # VLR lists the teams the other way round
    [s] = settled(exported_db)
    assert s.a_won == 0 and s.score == "0-2" and s.winner_id == 2     # team 1 (A when locked) lost 0-2
    assert pending(exported_db) == []


def test_lock_is_void_when_teams_change(exported_db, pred):
    exported_db.execute("INSERT INTO teams (team_id, name) VALUES (3, 'T3')")
    _upcoming(exported_db)
    lock_upcoming(exported_db, pred, "v3", now=NOW)
    _finish(exported_db, a=1, b=3)
    [s] = settled(exported_db)
    assert s.a_won is None and s.score is None
    live = wj.live_metrics(exported_db)
    assert (live.n, live.void, live.pending) == (0, 1, 0)


def test_live_results_and_metrics_in_export(exported_db, pred, tmp_path):
    _upcoming(exported_db, 900)
    _upcoming(exported_db, 903, "2026-01-06T10:00:00Z")
    lock_upcoming(exported_db, pred, "v3", now=NOW)
    _finish(exported_db, 900, sa=2, sb=1)
    files = {"predictions.json": wj.predictions_file(exported_db, pred), "results.json": wj.results_file(exported_db),
             "teams.json": wj.teams_file(exported_db, pred, active_days=5000), "metrics.json": wj.metrics_file(exported_db),
             "meta.json": wj.meta_file(exported_db, pred, "v3", [], {})}
    wj.write_all(tmp_path, files)
    preds = json.loads((tmp_path / "predictions.json").read_text())["predictions"]
    results = json.loads((tmp_path / "results.json").read_text())["results"]
    metrics = json.loads((tmp_path / "metrics.json").read_text())
    assert [p["match_id"] for p in preds] == [903]
    assert results[0]["source"] == "live" and results[0]["match_id"] == 900 and results[0]["period"] == "live"
    assert metrics["schema_version"] == S.SCHEMA_VERSION
    assert metrics["live"]["n"] == 1 and metrics["live"]["pending"] == 1 and metrics["live"]["since"] == NOW
    assert "\n" not in (tmp_path / "results.json").read_text()           # compact JSON


def _isolate_cli(monkeypatch, conn, tmp_path):
    """Point the site commands at a test database, with default settings and no frozen versions."""
    import valo.cli.site as cli_site
    from valo import config
    monkeypatch.setattr(cli_site, "open_db", lambda: conn)
    monkeypatch.setattr(config, "ELO_PARAMS_PATH", tmp_path / "x.json")
    monkeypatch.setattr(config, "MAP_MODEL_PATH", tmp_path / "y.json")
    monkeypatch.setattr(config, "FROZEN_DIR", tmp_path / "frozen")
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    monkeypatch.delenv("VALO_BACKUP_DIR", raising=False)
    monkeypatch.delenv("VALO_DISCORD_WEBHOOK", raising=False)


def test_daily_runs_end_to_end_without_network(exported_db, monkeypatch, tmp_path, capsys):
    from valo import cli
    _upcoming(exported_db, 900, "2099-01-05T10:00:00Z")
    _isolate_cli(monkeypatch, exported_db, tmp_path)
    out = tmp_path / "data"
    cli.main(["daily", "--skip-scrape", "--horizon", "40000", "--out", str(out)])
    text = capsys.readouterr().out
    assert "[3/5] lock: 1 new predictions" in text and "[4/5] export: 1 upcoming" in text
    assert sorted(p.name for p in out.iterdir()) == sorted(wj.S.FILES)
    assert "backup: valo-" in text and "HEALTH OK" in text
    assert len(list((tmp_path / "backups").glob("valo-*.db"))) == 1
    assert json.loads((tmp_path / "logs" / "health.json").read_text())["ok"] is True
    cli.main(["daily", "--skip-scrape", "--horizon", "40000", "--out", str(out)])
    assert "[3/5] lock: 0 new predictions" in capsys.readouterr().out


def test_mocks_only_while_no_real_matches(exported_db, monkeypatch, tmp_path, capsys):
    from valo import cli
    _isolate_cli(monkeypatch, exported_db, tmp_path)
    out = tmp_path / "data"
    args = ["daily", "--skip-scrape", "--horizon", "40000", "--out", str(out), "--mock-when-empty", "1"]
    cli.main(args)
    preds = json.loads((out / "predictions.json").read_text())["predictions"]
    assert [p["mock"] for p in preds] == [True]
    assert exported_db.execute("SELECT COUNT(*) FROM live_predictions").fetchone()[0] == 0   # mocks never lock
    _upcoming(exported_db, 905, "2099-01-05T10:00:00Z")
    cli.main(args)
    preds = json.loads((out / "predictions.json").read_text())["predictions"]
    assert [(p["match_id"], p["mock"]) for p in preds] == [(905, False)]
