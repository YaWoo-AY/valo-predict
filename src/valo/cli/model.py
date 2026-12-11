"""Model commands: backtests, tuning, frozen versions, the holdout report, predictions, ratings."""
from __future__ import annotations

from dataclasses import replace

from valo import config, settings
from valo.dates import days_ago, to_day
from valo.db import open_db
from valo.evaluate.metrics import log_loss_array

SPENT_NOTE = "test = Jul 2025-2026, SPENT: examined while diagnosing misses, so no longer an unbiased score."
HEADER = f"{'split':7} {'prediction':12} {'n':>5} {'log loss':>9} {'brier':>7} {'acc':>6} {'ECE':>6}"


def _row(split: str, kind: str, m: dict) -> str:
    return (f"{split:7} {kind:12} {m['n']:>5} {m['log_loss']:>9.4f} {m['brier']:>7.4f} "
            f"{m['accuracy']:>6.3f} {m['ece']:>6.3f}")


def cmd_elo_backtest(args) -> None:
    from valo.evaluate.backtest import load_dataset, run, save, tune
    conn = open_db()
    data = load_dataset(conn)
    print(f"{len(data.matches)} matches, {sum(len(m.maps) for m in data.matches)} maps")
    params = settings.load_elo_params()
    if args.tune:
        print("tuning on 2024 + H1 2025 (the test period is not used)...")
        params = tune(data, start=params)
        settings.save_elo_params(params, "Tuned by `python -m valo elo-backtest --tune` on map log loss over "
                                         "2024 + H1 2025.")
        print(f"saved {config.ELO_PARAMS_PATH}")
    result = run(data, params)
    run_id = save(conn, result)
    print(f"\nElo backtest (run {run_id}); coin flip log loss = 0.6931")
    print(HEADER)
    for split in ("train", "valid", "test"):
        for kind, m in result.metrics(split).items():
            print(_row(split, kind, m))
    print(f"\n{SPENT_NOTE}")
    print("Choose changes on train/valid; confirm them with `python -m valo holdout-report` on 2027+ matches.")


def cmd_map_backtest(args) -> None:
    from valo.evaluate import map_backtest as mb
    from valo.jobs import refresh_backtests
    conn = open_db()
    params = settings.load_elo_params()
    ms = settings.load_map_settings()
    if args.ablate:
        print("ablation on the validation period (Jan-Jun 2025); positive change = the group helps")
        for r in mb.ablate(conn, params, C=ms.C, feature_cfg=ms.features).itertuples():
            print(f"  {r.variant:22} log loss {r.log_loss:.4f}  change {r.change:+.4f} +/- {r.se:.4f}")
        return
    if conn.execute("SELECT 1 FROM bt_map_predictions WHERE model = 'elo' LIMIT 1").fetchone() is None:
        print("no Elo baseline yet: running it first")
        refresh_backtests(conn, map_model=False)
    groups = args.groups.split(",") if args.groups else ms.groups
    C = args.C if args.C is not None else ms.C
    print(f"map model features: {', '.join(groups)}" + (f" minus {', '.join(ms.exclude)}" if ms.exclude else "")
          + "  (monthly refits; takes about a minute)")
    res = mb.run(conn, params, groups=groups, C=C, feature_cfg=ms.features, exclude=ms.exclude)
    run_id = mb.save(conn, res, {"groups": groups, "C": C, "exclude": ms.exclude})
    print(f"\nmap model vs Elo (run {run_id}); coin flip log loss = 0.6931")
    print(HEADER)
    for split in mb.SCORED_SPLITS:
        for kind, m in mb.compare_to_elo(conn, res, split).items():
            print(_row(split, kind, m))
    print(f"\n{SPENT_NOTE} Decide on valid; confirm on the holdout.")
    v = res.veto_ll
    if v["steps"]:
        print(f"\nveto model, test: {v['model'] / v['steps']:.3f} log-likelihood per choice "
              f"(uniform guess {v['uniform'] / v['steps']:.3f})")
    print("\nweights (standardised):")
    for f, w in sorted(res.coefficients.items(), key=lambda kv: -abs(kv[1])):
        print(f"  {f:20} {w:+.3f}")


def cmd_tune_tier2(args) -> None:
    """Score tier 2 seeding settings on the dev periods only (2024 + H1 2025). Prints; changes nothing."""
    from valo.evaluate import map_backtest as mb
    from valo.evaluate.backtest import load_dataset, objective, run
    conn = open_db()
    data = load_dataset(conn)
    if not data.tier2:
        print("no tier 2 data yet: run `python -m valo scrape-tier2` first")
        return
    base = settings.load_elo_params()
    # Coverage: how many dev-period newcomers have any tier 2 record to seed from.
    newcomers = conn.execute(
        """SELECT t.team_id, MIN(m.date) FROM teams t JOIN tier1_matches m ON t.team_id IN (m.team_a, m.team_b)
           AND m.status = 'completed' GROUP BY t.team_id HAVING MIN(m.date) >= '2024-01-01'
           AND MIN(m.date) < '2025-07-01'""").fetchall()
    covered = sum(1 for t, d in newcomers if data.tier2.team_record(t, to_day(d), base.t2_window_days)[1] > 0)
    print(f"dev-period newcomers with tier 2 data: {covered} of {len(newcomers)}")
    if covered < len(newcomers) / 2:
        print("  (too few to judge yet: run the full `scrape-tier2` first)")

    # A positive seed lifts most newcomers (they won their way up), so the base gap must be able
    # to grow with it: tune the two together. Objective: map log loss over 2024 + H1 2025.
    print("\nElo: seed scale x new-team gap (map log loss, 2024 + H1 2025; lower is better)")
    gaps = (0.0, 50.0, 100.0, 150.0, 200.0, 300.0)
    scales = (0.0, 0.25, 0.5, 0.75, 1.0)
    print("  gap \\ scale " + "".join(f"{sc:>9}" for sc in scales))
    scores = {(sc, gap): objective(run(data, replace(base, t2_scale=sc, new_team_gap=gap)))
              for gap in gaps for sc in scales}
    for gap in gaps:
        print(f"  {gap:>11.0f} " + "".join(f"{scores[(sc, gap)]:>9.5f}" for sc in scales))
    best_scale, best_gap = min(scores, key=scores.get)
    no_seed_gap = min(gaps, key=lambda g: scores[(0.0, g)])
    print(f"  -> best: scale {best_scale}, gap {best_gap:.0f} ({scores[(best_scale, best_gap)]:.5f}); "
          f"best without a seed: gap {no_seed_gap:.0f} ({scores[(0.0, no_seed_gap)]:.5f})")

    ms = settings.load_map_settings()
    elo = replace(base, t2_scale=best_scale, new_team_gap=best_gap)
    print(f"\nMap model on valid (Jan-Jun 2025): player seed discount, with scale {best_scale}, gap {best_gap:.0f}")
    ref = None
    for disc in (0.0, 0.25, 0.5, 0.75):
        res = mb.run(conn, elo, groups=ms.groups, C=ms.C, verbose=False, exclude=ms.exclude,
                     feature_cfg=replace(ms.features, t2_player_discount=disc))
        v = res.series_preds[res.series_preds["split"] == "valid"]
        ll = log_loss_array(v["p_pre"].to_numpy(), v["a_won"].to_numpy())
        m = res.map_preds[res.map_preds["split"] == "valid"]
        mll = log_loss_array(m["p_map"].to_numpy(), m["y"].to_numpy())
        ref = ll if ref is None else ref
        d = ll - ref
        print(f"  discount {disc:<5} series {ll.mean():.4f} ({d.mean():+.4f} +/- {d.std(ddof=1) / len(d) ** 0.5:.4f})"
              f"   map {mll.mean():.4f}")
    print("\nNothing was changed. Pick settings from these dev-period numbers only; then freeze them as v4.")


def cmd_gain_report(args) -> None:
    """How sure is the series gain over Elo? Event-level bootstrap intervals, per period."""
    from valo.evaluate.significance import backtest_gains, live_gain
    conn = open_db()
    gains = backtest_gains(conn) + [g for g in [live_gain(conn)] if g]
    if not gains:
        print("no backtest yet: run `python -m valo map-backtest` first")
        return
    print("series gain over Elo = model minus Elo log loss per series (negative = the model is better);")
    print("intervals resample whole events, because series within an event are not independent\n")
    print(f"{'period':7} {'series':>6} {'events':>6} {'gain':>8} {'paired SE':>9}  {'95% interval':>19}  "
          f"{'model ahead':>11}  {'series for 2 SE':>15}")
    for g in gains:
        ci = f"{g.ci_low:+.4f} to {g.ci_high:+.4f}" if g.n_events > 1 else "(one event)"
        ahead = f"{g.share_below_zero:.0%}" if g.n_events > 1 else "-"
        print(f"{g.period:7} {g.n_series:>6} {g.n_events:>6} {g.gain:>+8.4f} {g.paired_se:>9.4f}  {ci:>19}  "
              f"{ahead:>11}  {g.series_for_2se or '-':>15}")
    sure = [g.period for g in gains if g.n_events > 1 and g.interval_excludes_zero]
    print("\n" + (f"the interval excludes zero for: {', '.join(sure)}" if sure else
                  "no interval excludes zero yet: the gain is consistent in direction but not proven"))
    print("see docs/preregistration.md for how the 2027 season will be judged")


def cmd_freeze(args) -> None:
    from valo.evaluate.holdout import freeze
    path = config.FROZEN_DIR / f"{args.name}.json"
    rec = freeze(path, args.name, settings.current_config(), args.note or "")
    print(f"froze {args.name} at {rec['frozen_at']} -> {path}")


def cmd_holdout_report(args) -> None:
    from valo.evaluate.holdout import MIN_HOLDOUT_SERIES, compare, gain_vs_elo, holdout_predictions, load_frozen
    conn = open_db()
    frozen_path = config.FROZEN_DIR / f"{args.frozen}.json"
    if not frozen_path.exists():
        print(f"no frozen version at {frozen_path}: run `python -m valo freeze {args.frozen}` first")
        return
    frozen_cfg = load_frozen(frozen_path)
    n = conn.execute("SELECT COUNT(*) FROM tier1_matches WHERE date >= '2027-01-01' AND status = 'completed'").fetchone()[0]
    print(f"holdout: {n} completed matches from 2027-01-01 (frozen {args.frozen}, {frozen_cfg['frozen_at'][:10]})")
    if n == 0:
        print("nothing to score yet: scrape the 2027 events, then re-run")
        return
    print("scoring the frozen version and the current candidate (two full walk-forwards)...")
    frozen_preds = holdout_predictions(conn, frozen_cfg)
    rows = compare(frozen_preds, holdout_predictions(conn, settings.current_config()))
    print(f"\n{'prediction':20} {'n':>5} {args.frozen:>9} {'candidate':>10} {'diff':>8} {'+/-':>7}")
    for r in rows:
        if not r["n"]:
            print(f"{r['kind']:20} {0:>5}")
            continue
        print(f"{r['kind']:20} {r['n']:>5} {r['frozen']:>9.4f} {r['candidate']:>10.4f} {r['diff']:>+8.4f} {r['se']:>7.4f}")
    series_n = next((r["n"] for r in rows if r["kind"].startswith("series (pre")), 0)
    print("\nnegative diff = the candidate is better. A fix counts as proven when diff is below zero by")
    print("about 2 standard errors" + (f"; with only {series_n} series that is unlikely yet: wait for more matches."
                                       if series_n < MIN_HOLDOUT_SERIES else "."))
    g = gain_vs_elo(conn, frozen_preds)
    if g:
        interval = (f"95% event interval {g.ci_low:+.4f} to {g.ci_high:+.4f}" if g.n_events > 1
                    else "one event so far, no interval yet")
        print(f"\n{args.frozen} vs Elo on the holdout (replay): gain {g.gain:+.4f} per series over {g.n_series} series "
              f"in {g.n_events} events, {interval}")
        print("judged by the rule in docs/preregistration.md; the live record (gain-report) is the primary analysis")


def cmd_predict(args) -> None:
    pred = settings.make_predictor(open_db())
    r = pred.predict(args.team_a, args.team_b, args.bo)
    a, b = r["team_a"].name, r["team_b"].name
    print(f"{a} vs {b}, Bo{args.bo} (data up to {pred.data_cutoff[:10]})")
    print(f"  {a} wins: {r['p_win']:.1%}    {b} wins: {1 - r['p_win']:.1%}")
    print("  scores: " + ", ".join(f"{x}-{y} {q:.0%}" for (x, y), q in r["scores"].items()))
    print("  maps most likely played: " + ", ".join(
        f"{mp} {m['p_selected']:.0%}" for mp, m in sorted(r["maps"].items(), key=lambda kv: -kv[1]["p_selected"])[:4]))
    for x in r["reasons"]:
        print(f"  reason: {x['team']}, {x['factor']}")


def cmd_ratings(args) -> None:
    rows = open_db().execute(
        """SELECT t.name, COALESCE(t.region, '?') AS region, r.rating + r.region_strength AS strength, r.maps_played,
                  (SELECT MAX(date) FROM tier1_matches m WHERE m.team_a = t.team_id OR m.team_b = t.team_id) AS last_played
           FROM team_ratings r JOIN teams t USING (team_id)
           WHERE r.model = 'elo' AND (? IS NULL OR t.region = ?)
           ORDER BY last_played >= ? DESC, strength DESC LIMIT ?""",
        (args.region, args.region, args.active_since or days_ago(365), args.top)).fetchall()
    if not rows:
        print("no ratings yet: run `python -m valo elo-backtest` first")
        return
    print(f"{'#':>3} {'team':28} {'region':9} {'rating':>7} {'maps':>5}  last played")
    for i, r in enumerate(rows, start=1):
        print(f"{i:>3} {r['name'][:28]:28} {r['region']:9} {r['strength']:>7.0f} {r['maps_played']:>5}  {r['last_played'][:10]}")


def register(sub) -> None:
    eb = sub.add_parser("elo-backtest")
    eb.add_argument("--tune", action="store_true", help="re-tune parameters on 2024 + H1 2025 first")
    eb.set_defaults(fn=cmd_elo_backtest)
    mbp = sub.add_parser("map-backtest")
    mbp.add_argument("--groups", help="comma-separated feature groups (default: the chosen set)")
    mbp.add_argument("--C", type=float, default=None, help="logistic regression regularisation")
    mbp.add_argument("--ablate", action="store_true", help="drop-one-group ablation on the validation period")
    mbp.set_defaults(fn=cmd_map_backtest)
    sub.add_parser("tune-tier2").set_defaults(fn=cmd_tune_tier2)
    sub.add_parser("gain-report").set_defaults(fn=cmd_gain_report)
    fz = sub.add_parser("freeze")
    fz.add_argument("name", help="version name, e.g. v1")
    fz.add_argument("--note", default="")
    fz.set_defaults(fn=cmd_freeze)
    hr = sub.add_parser("holdout-report")
    hr.add_argument("--frozen", default="v1")
    hr.set_defaults(fn=cmd_holdout_report)
    pr = sub.add_parser("predict")
    pr.add_argument("team_a")
    pr.add_argument("team_b")
    pr.add_argument("--bo", type=int, default=3, choices=[3, 5])
    pr.set_defaults(fn=cmd_predict)
    rt = sub.add_parser("ratings")
    rt.add_argument("--region", choices=["americas", "emea", "pacific", "china"])
    rt.add_argument("--top", type=int, default=20)
    rt.add_argument("--active-since", default=None,
                    help="teams that played since this date come first (default: the last 12 months)")
    rt.set_defaults(fn=cmd_ratings)
