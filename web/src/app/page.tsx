import Link from "next/link";
import { MockBadge, Panel } from "@/components/bits";
import { WinBar } from "@/components/WinBar";
import { getMetrics, logoMap, predictionsWithKeys } from "@/lib/data";
import { TeamLogo } from "@/components/TeamLogo";
import { dateTime, pct, teamLabel } from "@/lib/format";

export default function UpcomingPage() {
  const items = predictionsWithKeys();
  const metrics = getMetrics();
  const valid = metrics.periods.find((p) => p.period === "valid");
  const hasMock = items.some((i) => i.prediction.mock);
  const logos = logoMap();

  return (
    <div className="space-y-8">
      <section className="grid-bg -mx-5 border-b border-line px-5 pb-8 pt-4">
        <p className="label">Pro Valorant · VCT</p>
        <h1 className="mt-2 max-w-2xl text-3xl font-semibold leading-tight sm:text-4xl">
          Upcoming matches, priced map by map.
        </h1>
        <p className="mt-3 max-w-2xl text-mute">
          Win chances before the veto, the maps most likely to be played, and why the model leans the way it does.
          {valid && (
            <> On held-out 2025 matches it picked the series winner {pct(valid.model_series.accuracy)} of the time.</>
          )}
        </p>
      </section>

      {hasMock && (
        <p className="flex items-center gap-2 text-sm text-warn">
          <MockBadge /> No VCT matches are scheduled right now. These are hypothetical matchups between top teams.
        </p>
      )}

      {items.length === 0 ? (
        <Panel><p className="text-mute">No upcoming matches. Check back when the next event starts.</p></Panel>
      ) : (
        <div className="grid gap-5 md:grid-cols-2">
          {items.map(({ key, prediction: p }) => {
            const likely = p.scores.reduce((m, s) => (s.p > m.p ? s : m), p.scores[0]);
            const topMaps = p.maps.slice(0, 3).map((m) => m.map).join(", ");
            return (
              <Link key={key} href={`/match/${key}/`} className="group block">
                <Panel className="transition-colors group-hover:border-faint">
                  <div className="flex items-center justify-between gap-3">
                    <span className="label">{p.event ?? "VCT"} · Bo{p.best_of}</span>
                    {p.mock ? <MockBadge /> : <span className="label">{dateTime(p.date)}</span>}
                  </div>
                  <div className="mt-4 flex items-center justify-between gap-3">
                    <span className="flex min-w-0 items-center gap-2.5">
                      <TeamLogo {...logos[p.team_a.team_id]} name={p.team_a.name} tag={p.team_a.tag} />
                      <span className="truncate text-lg font-semibold text-a">{p.team_a.name}</span>
                    </span>
                    <span className="label">vs</span>
                    <span className="flex min-w-0 flex-row-reverse items-center gap-2.5">
                      <TeamLogo {...logos[p.team_b.team_id]} name={p.team_b.name} tag={p.team_b.tag} />
                      <span className="truncate text-right text-lg font-semibold text-b">{p.team_b.name}</span>
                    </span>
                  </div>
                  <div className="mt-3">
                    <WinBar pA={p.p_a_win} labelA={p.team_a.name} labelB={p.team_b.name} />
                  </div>
                  <div className="mt-4 flex flex-wrap justify-between gap-2 text-sm text-mute">
                    <span>
                      Most likely: <span className="num text-ink">{likely.score}</span>{" "}
                      ({teamLabel(Number(likely.score[0]) > Number(likely.score[2]) ? p.team_a : p.team_b)}),{" "}
                      <span className="num">{pct(likely.p)}</span>
                    </span>
                    <span>Likely maps: {topMaps}</span>
                  </div>
                </Panel>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
