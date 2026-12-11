# valo-predict

**Pro Valorant match odds, map by map.** A prediction system for VCT matches: it scrapes every
partnered-league and international match since 2023, rates teams, predicts each map, simulates
every possible map veto, and publishes locked predictions to a static site with a public track record.

**Live site:** https://yawoo-ay.github.io/valo-predict/

![valo-predict](web/public/og.png)

### What it does

- **Upcoming matches**: series win chances before the veto, the most likely score, the maps most
  likely to be played and the main reasons behind each pick.
- **Series simulator**: set the veto yourself or drag any map's odds and watch the series swing.
- **Track record**: every prediction scored against what happened, next to an Elo baseline.
  Predictions are locked before each match in an append-only table and can't be edited afterwards.
- **Team pages**: logo, rating history, recent form, map pool and player stats.
- **Light and dark themes**: follows the device setting, with a switch in the header; team logos use
  VLR's normal versions on the light theme and VLR's dark-mode versions on the dark one.
- **Players**: a sortable leaderboard of every current pro (rating, ACS, K/D, KAST, ADR, first kills),
  filterable by region.

### Results

Walk-forward backtest: every prediction uses only matches played before it.

| Period | Series log loss (lower is better) | Elo baseline | Series winner right |
|---|---|---|---|
| Jan–Jun 2025 (validation) | **0.640** | 0.647 | 61% of 296 |
| Jul 2025 – 2026 (test) | **0.653** | 0.663 | 63% of 824 |

A coin flip scores 0.693. The gain over Elo points the same way in both periods, but its 95% interval
(resampling whole events) still includes zero: promising, not proven. `python -m valo gain-report`
prints the intervals, and the Track record page shows them.

The real test is the 2027 season: those matches are never used for development, and predictions for
them are locked before they're played. How that season will be judged (metric, interval, decision
rule, and why about two seasons are needed) is fixed in advance in
[docs/preregistration.md](docs/preregistration.md).

### How it's built

| Part | Stack |
|---|---|
| Data | Python scraper for VLR.gg (cached, rate-limited, stops on a block), HTML parser, SQLite with migrations |
| Models | Map-level Elo; logistic-regression map model on point-in-time features (scikit-learn); veto model from each team's pick/ban habits; exact series odds over every possible veto |
| Evaluation | Walk-forward monthly refits, frozen model versions, an untouched holdout season, ablations; [what didn't work](#v4-search-dec-2026-no-change-v3-stays) is documented too |
| Site | Next.js static export, TypeScript, Tailwind CSS, D3 charts, Framer Motion; JSON contract validated with pydantic |
| Automation | Scheduled job scrapes, locks predictions, exports JSON and pushes; GitHub Actions builds and deploys to Pages |
| Internal tool | Streamlit dashboard for calibration, misses and ratings |

84 Python tests plus TypeScript tests for the series maths.

## Developer guide

### Code layout

| Where | What |
|---|---|
| `src/valo/cli/` | The commands, by area: `data.py` (scraping, reports), `model.py` (backtests, freezing, predictions), `site.py` (export, logos, lock, daily job) |
| `src/valo/jobs.py` | Multi-step jobs several commands share: scrape one event, active events, refresh the backtests |
| `src/valo/settings.py` | The model's current settings (`config/*.json`), frozen versions, and building a `Predictor` |
| `src/valo/dates.py` | Every date helper (all dates are UTC) |
| `src/valo/scrape/`, `parse/`, `load.py`, `db/` | VLR fetching (polite, cached), HTML parsing, loading into SQLite |
| `src/valo/ratings/`, `features/`, `models/` | Elo, point-in-time features, the map and veto models |
| `src/valo/evaluate/` | Backtests, metrics (the one home of log loss), the holdout protocol |
| `src/valo/predict.py`, `live.py` | Predicting upcoming matches; locking and scoring them |
| `src/valo/export/` | The website's JSON: schemas, builders, and `site.py`, which writes the whole data folder |
| `web/` | The Next.js site (reads `web/public/data/` at build time) |


- **Phase 1, data foundation:** a polite VLR.gg scraper, a parser and a SQLite database.
- **Phase 2, Elo baseline:** map-level Elo, a walk-forward backtest, and an internal Streamlit app.
- **Phase 3, map model:** point-in-time features, a logistic-regression map model refitted monthly,
  a veto model, and exact pre-veto series odds over every possible veto.

## Phase 2 quick start

```bash
pip install -e ".[dev,app]"            # adds pandas + streamlit
python -m valo elo-backtest            # scores the baseline with config/elo_params.json
python -m valo elo-backtest --tune     # re-tunes on 2024 + H1 2025 first (about 10 s)
python -m valo ratings --top 20
streamlit run streamlit_app/app.py     # internal tool: predictions, calibration, misses, ratings
```

## Phase 3 quick start

```bash
python -m valo map-backtest            # about a minute; scores map + series odds against Elo
python -m valo map-backtest --ablate   # drop-one-feature-group test on the validation period
streamlit run streamlit_app/app.py     # pick "Map model" in the sidebar
```

Results on the test period (Jul 2025 onward):

| Prediction | Elo | Map model |
| --- | --- | --- |
| Map, log loss | 0.678 | **0.675** (-0.003 +/- 0.002) |
| Series pre-veto, log loss | 0.664 | **0.653** (-0.011 +/- 0.006) |
| Series pre-veto, accuracy | 59.7% | **63.2%** |

Feature groups kept (chosen on the validation period): team strength, pick and side, players,
context. Dropped: map-pool win rates (teams ban their weak maps, so played maps carry little
extra signal) and round stats (pistol, attack, defence: already captured by strength).

Veto formats: `bo3`, `bo5`, `bo5_adv` (upper-bracket team bans twice). A match's active map pool
is the set of maps in its own 7-step veto, which handles pools that rotate mid-event.

## Predicting and exporting for the website

```bash
python -m valo predict "Paper Rex" T1           # any matchup, pre-veto odds + reasons (add --bo 5)
python -m valo export --mock-upcoming 4         # writes web/public/data/*.json (see web/README.md)
```

`scrape-event` and `scrape-events` now also load **upcoming** matches (teams known). Their pages
are always re-downloaded, and a match cached before it finished is re-downloaded once it completes.
`export` predicts every upcoming match from the state after the last completed one.

## Tier 2 seeding (Phase 4)

Teams new to the partnered leagues are the model's weakest spot. Their Challengers (tier 2)
results seed their starting point, and nothing else: tier 2 matches never enter Elo, training,
backtests or the website (everything tier-1-only reads the `tier1_matches` view).

```bash
python -m valo scrape-tier2 --dry-run      # the 36 newcomer teams since 2024
python -m valo scrape-tier2                # about an hour: their tier 2 matches in the year before joining
python -m valo report                      # shows "tier 2 (seeding only): N matches"
python -m valo tune-tier2                  # scores seeding settings on dev periods only; changes nothing
```

Result (Nov 2026): with 954 tier 2 matches covering 16 of the 17 dev-period newcomers, neither seed
helped (best team-seed scale 0 at every gap; player seed neutral to worse). Seeding stays off and
v3 stays the candidate. A next attempt would need opponent-adjusted tier 2 ratings (whole
Challengers leagues scraped), not raw win rates.

- **Team seed** (`t2_scale` in `config/elo_params.json`): a newcomer starts at region average − gap
  + scale × the Elo gap implied by its tier 2 map win rate (shrunk with 10 pseudo-maps at 50%).
- **Player seed** (`t2_player_discount` in `config/map_model.json` → `features`): a new player's
  rating is pulled toward 1 + discount × (tier 2 rating − 1) instead of 1.0; tier 1 maps take over.
- Both default to 0 (off), so frozen versions reproduce exactly. Choose values from `tune-tier2`,
  then `freeze v4` before the 2027 Kickoffs.

## v4 search (Dec 2026): no change, v3 stays

Tried on the development periods only (walk-forward, monthly refits; map log loss vs v3,
Jul 2024 – Jun 2025 unless noted). A change needed a gain clearly larger than its standard error.
Nothing passed, so there is no v4 and v3 goes into the 2027 Kickoffs. Code:
`scripts/experiments/v4_features.py`.

| Idea | Change | Verdict |
|---|---|---|
| Opponent-adjusted map strength (Elo residual per team and map) | −0.0002 ± 0.0003 | no map-specific signal, again |
| Map comfort (share of a team's maps on this map) | +0.0003 ± 0.0005 | no |
| Short-term form (45-day residual) | +0.0008 ± 0.0003 | worse |
| Head-to-head residual | +0.0011 ± 0.0007 | worse |
| Recent player form (60-day rating) | +0.0006 ± 0.0003 | worse |
| Round-share Elo | −0.0012 ± 0.0015 on H1 2025, +0.0001 to +0.0017 over all 2024–H1 2025 | unstable |
| Strength × decider interaction | −0.0005 ± 0.0008 (2024–H1 2025) | noise |
| Separate confidence for picked vs decider maps | +0.0017 ± 0.0028 out of sample | no |
| Half-life 90–365 days, player shrinkage 4–16 | all within ±0.0004 | current settings are fine |
| Weighting recent training maps more | +0.0003 to +0.0013 | worse |
| Regularisation C 0.01–1 | ±0.0001 | flat |

One real pattern, not yet usable: in hindsight the model is a little overconfident on picked
maps (calibration slope about 0.8) and underconfident on deciders (about 1.3), in both dev and
test. Fitting that out of sample didn't help; revisit once the 2027 data adds more deciders.

## Running it every day (Phase 6)

```bash
python -m valo lock                 # lock predictions for upcoming matches (first lock counts, forever)
python -m valo daily --publish      # scrape active events, lock, export, git commit + push the data
```

**Locking.** `live_predictions` is append-only: database triggers reject any UPDATE or DELETE.
A match is locked once its two teams are known and it starts within 14 days; it is scored after it
finishes. If VLR later records different teams for that match, the lock is void (shown, never scored).
The site's Upcoming page shows only locked predictions, and the Track record page shows the live
record separately from the backtest.

**On your PC (Windows Task Scheduler).** `scripts/daily.ps1` runs `daily --publish` (backtests are
refreshed when older than 7 days) and logs to `data/logs/`. Register it to run every 3 hours:

```powershell
schtasks /Create /TN "valo-predict daily" /SC HOURLY /MO 3 /F /TR "powershell -NoProfile -ExecutionPolicy Bypass -File E:\PROJECTS\valo-predict\scripts\daily.ps1"
schtasks /Run /TN "valo-predict daily"      # run once now to check
```

Every 3 hours rather than daily: playoff matches only get their teams when the previous round
ends, and a match can only be locked before it starts.

**Backups.** The database holds the only copy of the locked predictions, so every run copies it
to `data/backups/` (SQLite's online backup, then an integrity check and a count of the locked
predictions). It keeps the newest 8 copies (about a day of runs) plus the newest copy of each of the
last 30 days, about 38 files. A copy on the same disk doesn't survive the disk, so
point `VALO_BACKUP_DIR` at a folder that leaves the PC, such as a OneDrive or Google Drive folder
or a USB drive, and each copy is mirrored there too:

```powershell
setx VALO_BACKUP_DIR "G:\My Drive\valo-backups"   # Google Drive for desktop; once, new runs pick it up
python -m valo backup                                              # a copy now, to check
```

To restore, stop the scheduled task and copy the newest `valo-*.db` over `data/valo.db`.

**Health checks.** Each run ends with checks for the things that would quietly damage the live
record, writes them to `data/logs/health.json`, and exits with code 2 when one alerts, so Task
Scheduler's "Last Run Result" shows `0x2`:

| Check | Alerts when |
| --- | --- |
| scrape | VLR refused a request and the scrape stopped |
| parse warnings | this run's share of flagged matches is above twice the usual share (or 25 points above it): VLR may have changed its pages |
| missed locks | a tier 1 match from 2027 on, played in the last 14 days, has no locked prediction |
| locks due | a match with both teams known starts within 6 hours and is not locked |
| backup | the newest backup is more than 26 hours old |
| off-PC backup | `VALO_BACKUP_DIR` is set but can't be read (e.g. Google Drive for desktop isn't running) or its newest copy is more than 26 hours old |

`python -m valo health` runs the checks on their own.

**Discord alerts.** Create a webhook for a channel of yours (Discord: channel settings →
Integrations → Webhooks → New Webhook → Copy Webhook URL) and set it once:

```powershell
setx VALO_DISCORD_WEBHOOK "https://discord.com/api/webhooks/..."   # keep this URL private
python -m valo health --test-discord                              # in a new window: sends a test message
```

The daily job then posts when a check starts failing or the failures change, once a day while
they persist, and once when everything passes again. Healthy runs send nothing.

**Publishing (GitHub Pages).** `--publish` commits `web/public/data` and pushes. The workflow
`.github/workflows/pages.yml` then builds `web/` and deploys it. One-time setup on GitHub:
Settings → Pages → Build and deployment → Source: **GitHub Actions**. Also commit
`web/package-lock.json` (the workflow installs exactly those versions). The site appears at
`https://<user>.github.io/valo-predict/`.

## Evaluation protocol (from Phase 4)

| Period | Dates | Use |
| --- | --- | --- |
| burn-in | 2023 | ratings settle; not scored |
| train + valid | 2024 – Jun 2025 | **the only periods used to choose anything** |
| test | Jul 2025 – 2026 | reported, but **spent**: examined while diagnosing misses (Nov 2026) |
| holdout | 2027 onward | never shown by normal commands; only `holdout-report` scores it |

```bash
python -m valo freeze v3 --note "what changed"   # lock settings before new data arrives (never overwritten)
python -m valo holdout-report --frozen v3        # frozen version vs current settings, and vs Elo, on 2027+ matches
python -m valo gain-report                        # how sure the gain over Elo is: event-bootstrap intervals
```

Frozen so far: `v1` (Phase 3 as delivered), `v2` (v1 + new-team cold start + experience cap 80)
and `v3` (v2 without `region_diff`, the current candidate: its weight was near zero and the wrong sign,
neutral on dev, but it swung late-2026 cross-region predictions by about 14 points). A fix counts as proven only when it beats the frozen version on the holdout
by about two standard errors. Current settings live in `config/elo_params.json` and `config/map_model.json`.

Periods: 2023 burn-in (not scored) · 2024 train · Jan–Jun 2025 valid · **Jul 2025 onward test**.
Parameters are tuned on train + valid only; the test numbers are the baseline later models must beat.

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
4. **Then load every event** listed in `config/events.csv` (partnered leagues + internationals, 2023 onward):
   ```bash
   python -m valo scrape-events --dry-run     # check the list first
   python -m valo scrape-events
   ```
   Set `include` to 0 or 1 in the CSV to skip or add an event. Re-running is cheap: finished match pages come from the cache.

## Commands

| Command | What it does |
| --- | --- |
| `init-db` | Creates `data/valo.db` from `src/valo/db/schema.sql` |
| `scrape-event EVENT [--tier] [--region] [--limit]` | Lists an event's matches and loads every completed one |
| `scrape-events [--file] [--limit] [--dry-run]` | Loads every `include=1` event in `config/events.csv` |
| `reparse` | Re-parses every cached page into the database, with no network (use after a parser fix). Only events with `include=1` are kept |
| `save-fixture MATCH_ID` | Copies a match page into `tests/fixtures/real/` for the real-page tests |
| `report [--category C]` | Row counts, coverage by year and region, and warnings grouped by category |
| `fetch-logos` | Downloads missing team logos into `web/public/logos/`: VLR's normal and dark-mode versions, for the light and dark themes (the daily job does this too) |
| `backup` | Copies the database to `data/backups/` (and `VALO_BACKUP_DIR` if set); keeps the newest 8 plus one a day for 30 days |
| `health [--test-discord]` | Missed or overdue locks and a stale backup; exit code 2 on an alert. `--test-discord` sends a test message to `VALO_DISCORD_WEBHOOK` |
| `purge-event EVENT_ID` | Deletes one event and its matches from the database; cached pages are kept |

## How scraping stays polite

- Every page is cached in `data/raw_html/` and never downloaded twice.
- One request every 3 seconds (`VALO_DELAY` to change it); 429 and 5xx responses back off and retry.
- A **403 stops the run**. If the site blocks the scraper, scrape less often or contact the site; don't work around it.

## What's parsed vs left for later

Parsed now: event, stage, date, teams, series score, Bo format, veto steps, first-ban team, maps (score, winner,
`picked_by`, starting side), rounds (winner, side, win type), and per-map player stats.

Filled later: seeds, bracket and `priority_source` (from Liquipedia), economy per round (VLR's economy tab),
rosters and transfers, patches, and the active map pool for each event.

Parse problems never crash a run. They are stored in `matches.parse_warnings` as `category: detail` and counted by `report`:

| Category | Meaning | What happens |
| --- | --- | --- |
| `note` | VLR admin note, e.g. lobby remake or missing stats | Kept in `matches.header_notes` |
| `veto-missing` | No veto on the page | Picks come from the page's PICK markers if present |
| `pick-mismatch` | Veto text and PICK marker disagree | The PICK marker wins (it sits on the map actually played) |
| `players-incomplete` / `rounds-missing` | Partial stats for a map | Map kept for results; `maps.stats_complete = 0` keeps it out of stat features |
| `score-mismatch`, `header` | Something structural is off | Look at the page |

Showmatches are left out of the database entirely.
