# valo-predict

Predicts pro Valorant results map by map, simulates each series, and tracks its own accuracy.
This is **Phase 1: data foundation**: a polite VLR.gg scraper, a parser and a SQLite database.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
export VALO_USER_AGENT="valo-predict/0.1 (personal project; you@example.com)"   # identify yourself
python -m valo init-db
pytest
```

## First real run (do this before scraping a whole season)

1. **Check the site's rules.** Read https://www.vlr.gg/robots.txt and the terms. The fetcher also checks robots.txt itself.
2. **Save three real pages as fixtures** and run the real-page tests. These prove the selectors match the live site:
   ```bash
   python -m valo save-fixture <match_id>     # the number in a VLR match URL, e.g. vlr.gg/353177/...
   pytest tests/test_real_fixtures.py -v
   ```
   Pick a Bo3, a Bo5 and an early-2023 match. If a test fails, fix the selector in `src/valo/parse/vlr_match.py`.
3. **Load one event with a limit:**
   ```bash
   python -m valo scrape-event https://www.vlr.gg/event/2097/valorant-champions-2024 --limit 5
   python -m valo report
   ```
4. **Then load the full events** (all four partnered leagues + Masters + Champions, 2023 onward):
   ```bash
   python -m valo scrape-event <event url> --region pacific      # league events
   python -m valo scrape-event <event url>                       # internationals: no region
   ```

## Commands

| Command | What it does |
| --- | --- |
| `init-db` | Creates `data/valo.db` from `src/valo/db/schema.sql` |
| `scrape-event EVENT [--tier] [--region] [--limit]` | Lists an event's matches and loads every completed one |
| `reparse` | Re-parses every cached page into the database, with no network (use after a parser fix) |
| `save-fixture MATCH_ID` | Copies a match page into `tests/fixtures/real/` for the real-page tests |
| `report` | Row counts, plus matches flagged with parse warnings |

## How scraping stays polite

- Every page is cached in `data/raw_html/` and never downloaded twice.
- One request every 3 seconds (`VALO_DELAY` to change it); 429 and 5xx responses back off and retry.
- A **403 stops the run**. If the site blocks the scraper, scrape less often or contact the site; don't work around it.

## What's parsed vs left for later

Parsed now: event, stage, date, teams, series score, Bo format, veto steps, first-ban team, maps (score, winner,
`picked_by`, starting side), rounds (winner, side, win type), and per-map player stats.

Filled later: seeds, bracket and `priority_source` (from Liquipedia), economy per round (VLR's economy tab),
rosters and transfers, patches, and the active map pool for each event.

Parse problems never crash a run. They are stored in `matches.parse_warnings` and listed by `report`.
