"""Writing the whole website data folder in one go: the five JSON files, plus team logos.

Used by `python -m valo export` and by the scheduled `daily` job, so both produce the same files.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from valo import settings
from valo.export import write_json as wj


@dataclass
class ExportSummary:
    paths: list[Path]
    upcoming: int          # real (locked) upcoming predictions
    mocks: int             # hypothetical matchups added
    live_results: int      # settled live predictions
    teams: int
    missing_logos: int     # teams without a logo file yet
    version: str


def export_site(conn: sqlite3.Connection, out: Path, pred=None, version: str | None = None,
                mock_upcoming: int = 0, mock_when_empty: int = 0) -> ExportSummary:
    """Validate and write predictions, results, teams, metrics and meta to `out`.

    `mock_when_empty`: add that many hypothetical matchups only while no real match is upcoming
    (between events), so the site is never empty; they are badged "mock" and never scored.
    Requires a map-model backtest (see has_backtest)."""
    from valo.live import pending
    pred = pred or settings.make_predictor(conn)
    version = version or settings.version_name()
    mocks = mock_upcoming or (mock_when_empty if not pending(conn) else 0)
    predictions = wj.predictions_file(conn, pred, mock_upcoming=mocks)
    results = wj.results_file(conn)
    teams = wj.teams_file(conn, pred, logos_dir=wj.logos_dir_for(out))
    metrics = wj.metrics_file(conn)
    counts = {"predictions": len(predictions.predictions), "results": len(results.results),
              "teams": len(teams.teams), **{f"matches_{k}": v for k, v in wj.split_counts(conn).items()}}
    meta = wj.meta_file(conn, pred, version, settings.frozen_versions(), counts)
    paths = wj.write_all(out, {"predictions.json": predictions, "results.json": results, "teams.json": teams,
                               "metrics.json": metrics, "meta.json": meta})
    return ExportSummary(
        paths=paths, upcoming=sum(not p.mock for p in predictions.predictions), mocks=mocks,
        live_results=metrics.live.n if metrics.live else 0, teams=len(teams.teams),
        missing_logos=sum(1 for t in teams.teams if t.logo is None), version=version)


def has_backtest(conn: sqlite3.Connection) -> bool:
    """The site's track record comes from the map-model backtest: nothing to export without it."""
    return conn.execute("SELECT 1 FROM bt_series_predictions WHERE model = 'map_lr' LIMIT 1").fetchone() is not None


def update_logos(conn: sqlite3.Connection, out: Path, fetcher=None) -> tuple[int, bool]:
    """Download missing logos for the active teams into out's sibling logos/ folder.
    Returns (new files, blocked)."""
    return wj.fetch_logos(conn, fetcher or wj.night_fetcher(), wj.logos_dir_for(out), wj.active_team_ids(conn))
