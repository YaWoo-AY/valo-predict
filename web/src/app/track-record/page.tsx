import { Panel } from "@/components/bits";
import { GainChart, PERIOD_LABEL } from "@/components/GainChart";
import { RollingChart } from "@/components/RollingChart";
import { getMeta, getMetrics, getResults } from "@/lib/data";
import { pct, shortDate, teamLabel } from "@/lib/format";
import { preview } from "@/lib/site";

export const metadata = preview("Track record · valo-predict",
  "How the model's predictions scored against what actually happened, compared with an Elo baseline.", "/track-record/");

export default function TrackRecordPage() {
  const metrics = getMetrics();
  const results = getResults().results;
  const meta = getMeta();
  const lm = metrics.live ?? null;
  const rec = metrics.record_vs_elo;
  const gains = metrics.gain_vs_elo ?? [];
  const test = gains.find((g) => g.period === "test");
  const proven = gains.filter((g) => g.ci_high < 0);

  return (
    <div className="space-y-6">
      <div>
        <p className="label">Track record</p>
        <h1 className="mt-2 text-3xl font-semibold">Scored against what happened.</h1>
        <p className="mt-2 max-w-2xl text-mute">
          Log loss rewards confident correct calls and punishes confident wrong ones; lower is better and a coin
          flip scores {metrics.coin_flip_log_loss.toFixed(3)}. Elo is the simple baseline the model has to beat.
        </p>
      </div>

      {lm && lm.n > 0 && lm.model && lm.elo ? (
        <Panel className="border-a/40">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="label">Live record · locked before each match{lm.since ? ` since ${shortDate(lm.since)}` : ""}</h2>
            <span className="text-xs text-mute">{lm.pending} waiting{lm.void ? ` · ${lm.void} void (teams changed)` : ""}</span>
          </div>
          <div className="mt-4 grid gap-6 sm:grid-cols-3">
            <div>
              <p className="num text-3xl font-semibold text-a">{lm.model.log_loss.toFixed(3)}</p>
              <p className="text-sm text-mute">model log loss · Elo <span className="num">{lm.elo.log_loss.toFixed(3)}</span></p>
            </div>
            <div>
              <p className="num text-3xl font-semibold">{pct(lm.model.accuracy)}</p>
              <p className="text-sm text-mute">winner right, {lm.n} series</p>
            </div>
            <div>
              <p className="num text-3xl font-semibold">{pct(lm.model.ece, 1)}</p>
              <p className="text-sm text-mute">calibration error</p>
            </div>
          </div>
          {lm.n < 40 && <p className="mt-3 text-xs text-faint">Fewer than 40 series: too few to judge yet.</p>}
        </Panel>
      ) : (
        <Panel className="border-warn/40">
          <p className="text-sm">
            <span className="text-warn">
              {lm && lm.pending ? `${lm.pending} predictions locked, waiting for results.` : "No live predictions yet."}
            </span>{" "}
            <span className="text-mute">
              Everything below is a walk-forward replay: each prediction used only earlier matches, but none were
              published in advance. Live predictions, locked before each match, start with the 2027 season.
            </span>
          </p>
        </Panel>
      )}

      <div className="grid gap-5 md:grid-cols-3">
        {metrics.periods.map((p) => (
          <Panel key={p.period}>
            <p className="label">{p.period === "valid" ? "Jan–Jun 2025" : "Jul 2025 – 2026"}{p.spent ? " · spent*" : ""}</p>
            <p className="num mt-3 text-3xl font-semibold text-a">{p.model_series.log_loss.toFixed(3)}</p>
            <p className="text-sm text-mute">series log loss · Elo <span className="num">{p.elo_series.log_loss.toFixed(3)}</span></p>
            <p className="mt-2 text-sm">
              Winner right <span className="num">{pct(p.model_series.accuracy)}</span>
              <span className="text-mute"> of {p.model_series.n} series</span>
            </p>
          </Panel>
        ))}
        <Panel>
          <p className="label">When model and Elo disagree</p>
          <p className="num mt-3 text-3xl font-semibold">
            <span className="text-a">{rec.model_right}</span><span className="text-faint"> – </span>
            <span className="text-mute">{rec.elo_right}</span>
          </p>
          <p className="text-sm text-mute">model vs Elo, {rec.series_where_favourites_differ} series</p>
        </Panel>
      </div>

      {gains.length > 0 && (
        <Panel>
          <h2 className="label">How sure is the gain over Elo?</h2>
          <p className="mt-2 max-w-3xl text-sm text-mute">
            Gain per series = model minus Elo log loss, so left of zero means the model did better. The bars are 95%
            intervals from resampling whole events, because series in the same event are not independent.
          </p>
          <div className="mt-4"><GainChart gains={gains} /></div>
          <p className="mt-3 max-w-3xl text-sm">
            {proven.length > 0 ? (
              <>The interval is entirely below zero for {proven.map((g) => PERIOD_LABEL[g.period]).join(" and ")}.</>
            ) : (
              <>
                No interval is entirely below zero yet: the model is ahead in every period, but not by enough to rule out
                luck.{test?.series_for_2se ? <> At the gain seen in the test period, about{" "}
                <span className="num">{test.series_for_2se.toLocaleString("en")}</span> series are needed to settle it
                (a season has roughly 500 to 600).</> : null}
              </>
            )}
          </p>
        </Panel>
      )}

      <Panel>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="label">3-month rolling log loss</h2>
          <span className="text-xs text-mute">
            <i className="mr-1.5 inline-block h-0.5 w-4 bg-a align-middle" />model
            <i className="ml-4 mr-1.5 inline-block h-0.5 w-4 bg-mute align-middle" />Elo
          </span>
        </div>
        <div className="mt-3"><RollingChart monthly={metrics.monthly} coinFlip={metrics.coin_flip_log_loss} /></div>
      </Panel>

      <Panel>
        <h2 className="label mb-3">Latest results</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left">
              <tr>
                <th className="label hidden pb-2 font-normal sm:table-cell">Date</th>
                <th className="label pb-2 font-normal">Match</th>
                <th className="label pb-2 font-normal">Model</th>
                <th className="label pb-2 font-normal">Result</th>
                <th className="pb-2"><span className="sr-only">Favourite won</span></th>
              </tr>
            </thead>
            <tbody>
              {results.slice(0, 40).map((r) => {   // live results come first, then the backtest
                const favA = r.p_a_win >= 0.5;
                const fav = favA ? r.team_a : r.team_b;
                const winner = r.winner_id === r.team_a.team_id ? r.team_a : r.team_b;
                return (
                  <tr key={r.match_id} className="border-t border-line">
                    <td className="num hidden py-2 pr-3 text-mute sm:table-cell">{shortDate(r.date)}</td>
                    <td className="py-2 pr-3">{teamLabel(r.team_a)} vs {teamLabel(r.team_b)}
                      <span className="ml-2 hidden text-xs text-faint lg:inline">{r.event}</span>
                      <span className="num block text-xs text-faint sm:hidden">{shortDate(r.date)}</span></td>
                    <td className="py-2 pr-3">{teamLabel(fav)} <span className="num text-mute">{pct(favA ? r.p_a_win : 1 - r.p_a_win)}</span></td>
                    <td className="py-2 pr-3">{teamLabel(winner)}{" "}
                      <span className="num text-mute">{(() => {   // winner's side first, e.g. "2-1"
                        const [x, y] = r.score.split("-").map(Number);
                        return `${Math.max(x, y)}-${Math.min(x, y)}`;
                      })()}</span></td>
                    <td className={`py-2 text-xs ${r.favourite_won ? "text-a" : "text-b"}`}>
                      {r.favourite_won ? "✓" : "✗"}
                      {r.source === "live" && <span className="label ml-2 text-a">live</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Panel>
      <p className="text-xs text-faint">* {meta.notes[1] ?? "The later period was examined while improving the model."}</p>
    </div>
  );
}
