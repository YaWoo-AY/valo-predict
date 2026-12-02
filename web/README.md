# Website data (JSON format v1.0)

The Python side writes five files to `web/public/data/`. The website reads only these.

```bash
python -m valo export                      # real upcoming matches only
python -m valo export --mock-upcoming 4    # + 4 hypothetical matchups for building the site (mock: true)
python -m valo export --schema             # + JSON Schema files in web/public/data/schema/
```

| File | What it holds | Main use |
| --- | --- | --- |
| `predictions.json` | Upcoming series: pre-veto odds, score distribution, chance each map is played, map odds by picker, top 3 reasons | Upcoming page, match detail, series simulator |
| `results.json` | Every past prediction with the actual result and the Elo comparison | Track record page |
| `teams.json` | Rating, rank, monthly rating history, map pool strength, last lineup, last 10 series, logo path, player stats (last 180 days) | Teams, team pages, Players |
| `metrics.json` | Log loss by period, monthly and 3-month rolling log loss vs Elo, calibration, record when model and Elo disagree | Track record charts |
| `meta.json` | Model version, frozen versions, data cutoff, counts, notes | Footer, "about the model" |

## Rules the site can rely on

- Every file has `schema_version`. A new **major** version means a breaking change: refuse to render
  a major version you don't know. A new **minor** version only adds optional fields.
- Probabilities are 0–1. Dates are ISO-8601 UTC (`2026-10-18T02:00:00Z`).
- Series scores are `"a-b"` from team A's side. `scores` and `predicted_scores` are ordered from
  team A's best result to its worst, which is ready to draw as a bar chart.
- `predictions[].maps[]` is sorted by `p_selected`, most likely first. Across all maps,
  `p_selected` sums to 3 for a Bo3 and 5 for a Bo5.
- `mock: true` marks hypothetical matchups. Never show them as real predictions.
- `results[].source` is `"backtest"` for walk-forward replays and `"live"` for predictions locked
  before the match. The track record should keep these visibly apart.
- `reasons[].factor` is plain English from the favoured team's side, e.g. "higher-rated players".

## TypeScript types

Generate the types from the schema files, so the site breaks at compile time if the format changes:

```bash
npx json-schema-to-typescript web/public/data/schema/predictions.schema.json > web/src/lib/types/predictions.ts
# repeat for results, teams, metrics, meta
```

## Series simulator (client side)

For a Bo3 with team A's map win chances p1, p2 and p3 in play order, the chance A wins is
p1·p2 + p1·(1−p2)·p3 + (1−p1)·p2·p3. The map odds by picker (`p_a_if_a_picks`, `p_a_if_b_picks`,
`p_a_if_decider`) are in each prediction, so the simulator can recompute live as the user changes the veto.
