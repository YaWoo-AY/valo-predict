# Pre-registration: evaluating valo-predict on the 2027 season

Registered 2026-12-09, before the first 2027 match. This file fixes how the model will be judged, so
the result cannot be shaped after the fact. Any later change is added under **Deviations** with its
date and reason; nothing above that heading is edited once the 2027 Kickoffs start.

## What is being tested

**Claim:** the frozen model v3 predicts series winners better than the Elo baseline, measured by
pre-veto series log loss on tier 1 VCT series it has never seen.

| Item | Fixed value |
|---|---|
| Model | v3, frozen 2026-11-29T09:58:42Z, settings in `config/frozen/v3.json` |
| Fingerprint of `config/frozen/v3.json` | SHA-256 `aadff2aa6ec82c0b9f19e3d0059028baccbd035da74f68a3c4700732f0635fae` |
| Baseline | Map-level Elo with the same frozen settings (the `elo` block of v3) |
| Matches | Every completed tier 1 series from 2027-01-01: the VCT partnered leagues and internationals listed in `config/events.csv` |
| Excluded | Forfeits, showmatches, and locks voided because VLR later recorded different teams |
| Primary metric | Mean series log loss before the veto (natural log; a coin flip scores 0.693) |
| Secondary metrics | Series accuracy, Brier score, expected calibration error, map log loss |

## Two analyses

1. **Primary: the live record.** Predictions locked before each match by the scheduled job and kept
   in the append-only `live_predictions` table (database triggers refuse any update or delete). A lock
   is made only while VLR lists the match as upcoming and its scheduled start is still in the future.
   Each lock stores both the model's and Elo's series odds, so the comparison is on identical matches.
2. **Secondary: the holdout replay.** All 2027 series replayed walk-forward with the frozen settings
   (`python -m valo holdout-report`). It covers matches the live job missed, for example while the PC
   was off. It is reported next to the live record, never instead of it.

## How the result is computed

- **Gain** = model log loss minus Elo log loss, per series. Negative means the model did better.
- **Interval:** 95% interval from a block bootstrap that resamples whole events (10,000 draws, seed
  2027), because series in the same event share teams, patch and format and are not independent.
  This is `python -m valo gain-report`, and the same numbers are on the site's Track record page.
- Reported for each season on its own and for all seasons pooled.

## Decision rule

| Outcome of the pooled interval | What will be said |
|---|---|
| Entirely below zero | v3 beats Elo on unseen matches |
| Includes zero | v3 is not yet distinguishable from Elo; the gain is reported with its interval |
| Entirely above zero | Elo beats v3; this is reported as plainly as a win would be |

No other wording is used for the headline result.

## Expected sample size

On the July 2025 to October 2026 backtest, the gain was −0.0101 per series with a paired standard
deviation of about 0.173. At that effect size about 1,170 series are needed for the gain to reach two
standard errors, more once events are resampled. Tier 1 seasons had 498 completed series in 2025 and
622 in 2026, so **one season is not expected to settle the question; about two are.** An
inconclusive first season is the expected outcome, not a failure.

## Rules for changing the model

- v3 is not changed during a season.
- A new version (for example v4) is frozen with `python -m valo freeze` before a season starts and is
  judged only on matches after its freeze date, with the same rules as above.
- v3's live record keeps being reported after any newer version starts, so no result is replaced by a
  better-looking one.

## Reporting commitments

- The result is published every season on the Track record page and in the README, whatever it shows.
- A bookmaker-odds comparison, if added, is reported separately on its own subset of matches and is
  not part of the headline claim.

## Deviations

None so far.
