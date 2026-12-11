"""Command line: python -m valo <command> ...

Data (valo.cli.data)
  init-db                         create data/valo.db with the schema
  scrape-event EVENT [--tier N] [--region R] [--limit N]
                                  download (or reuse cached) match pages for an event and load them
  scrape-events [--file] [--limit N] [--dry-run]
                                  load every event in config/events.csv (include=1 rows)
  scrape-tier2 [--dry-run]        load newcomers' Challengers matches (tier 2, seeding only)
  reparse                         re-parse every cached match page into the database (no network)
  save-fixture MATCH_ID           copy a cached/downloaded match page into tests/fixtures/real/
  report [--category C]           row counts, coverage, and parse warnings grouped by category
  purge-event EVENT_ID            delete an event and its matches from the database (cache kept)

Model (valo.cli.model)
  elo-backtest [--tune]           run (and optionally re-tune) the Elo baseline; prints the scores
  map-backtest [--ablate]         map model + veto model + series odds, scored against Elo
  tune-tier2                      score tier 2 seeding settings on the dev periods (changes nothing)
  predict TEAM_A TEAM_B [--bo 5]  pre-veto odds for any matchup, from the current state
  freeze NAME [--note]            save the current settings as a frozen version (never overwritten)
  holdout-report [--frozen v1]    score frozen vs current settings on 2027+ matches (the only holdout view)
  gain-report                     how sure the series gain over Elo is: event-bootstrap intervals per period
  ratings [--region R] [--top N]  current Elo ratings

Site (valo.cli.site)
  export [--mock-upcoming N]      write the website JSON (predictions, results, teams, metrics, meta)
  fetch-logos                     download missing team logos into web/public/logos (needs a reparse first)
  lock [--horizon 14]             lock predictions for upcoming matches (append-only; first lock counts)
  daily [--backtest] [--build-site] [--publish]
                                  the scheduled job: scrape, lock, export, backup, (build), (publish),
                                  then health checks (exit code 2 on an alert)
  backup                          copy the database to data/backups (and VALO_BACKUP_DIR if set), keep 14
  health                          check for missed or overdue locks and a stale backup
"""
from __future__ import annotations

import argparse
import logging

from valo.cli import data, model, site


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="valo", description="Pro Valorant match prediction.",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for module in (data, model, site):
        module.register(sub)
    return p


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = build_parser().parse_args(argv)
    args.fn(args)
