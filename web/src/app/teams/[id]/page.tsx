import Link from "next/link";
import { notFound } from "next/navigation";
import { Panel } from "@/components/bits";
import { PlayerTable } from "@/components/PlayerTable";
import { RatingHistory } from "@/components/RatingHistory";
import { TeamLogo } from "@/components/TeamLogo";
import { getTeams } from "@/lib/data";
import { pct, REGION_LABEL, shortDate } from "@/lib/format";
import { preview } from "@/lib/site";

export function generateStaticParams() {
  return getTeams().teams.map((t) => ({ id: String(t.team_id) }));
}

export async function generateMetadata({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const team = getTeams().teams.find((t) => String(t.team_id) === id);
  if (!team) return { title: "Team · valo-predict" };
  return preview(`${team.name} · valo-predict`,
    `${team.name}: rated ${team.rating.toFixed(0)}, #${team.rating_rank} of all VCT partnered teams. Rating history, form and map pool.`,
    `/teams/${id}/`);
}

export default async function TeamPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const file = getTeams();
  const teams = file.teams;
  const statsSince = file.stats_since;
  const team = teams.find((t) => String(t.team_id) === id);
  if (!team) notFound();
  const names = new Map(teams.map((t) => [t.team_id, t.name]));
  const wins = team.recent_form.filter((f) => f.won).length;
  const pool = [...team.map_pool].sort((a, b) => b.win_rate - a.win_rate);

  return (
    <div className="space-y-6">
      <Link href="/teams/" className="text-sm text-mute hover:text-ink">← All teams</Link>

      <Panel>
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex items-center gap-4">
            <TeamLogo logo={team.logo} logoLight={team.logo_light} name={team.name} tag={team.tag} size="lg" />
            <div>
              <p className="label">{team.region ? REGION_LABEL[team.region] : "Region unknown"}</p>
              <h1 className="mt-1 text-3xl font-semibold">{team.name}</h1>
            </div>
          </div>
          <div className="flex gap-8 text-right">
            <div><p className="label">Rating</p><p className="num text-2xl font-semibold text-a">{team.rating.toFixed(0)}</p></div>
            <div><p className="label">Rank</p><p className="num text-2xl font-semibold">#{team.rating_rank}</p></div>
            <div><p className="label">Last 10</p><p className="num text-2xl font-semibold">{wins}–{team.recent_form.length - wins}</p></div>
          </div>
        </div>
        {!team.reliable && (
          <p className="mt-4 border-l-2 border-warn/60 pl-3 text-sm text-mute">
            Only {team.maps_played} maps so far: this rating is still mostly the starting guess for a new team.
          </p>
        )}
      </Panel>

      <Panel>
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="label">Players</h2>
          {statsSince && <span className="text-xs text-faint">Tier 1 maps since {shortDate(statsSince)}</span>}
        </div>
        <PlayerTable players={team.players ?? []} />
        {(team.players?.length ?? 0) === 0 && team.roster.length > 0 && (
          <p className="mt-2 text-sm text-mute">Last known lineup: {team.roster.map((p) => p.handle).join(", ")}</p>
        )}
      </Panel>

      <Panel>
        <h2 className="label mb-3">Rating history</h2>
        <RatingHistory points={team.rating_history} />
        <p className="mt-2 text-xs text-faint">Dashed line: 1500, where every team starts. Month-end values.</p>
      </Panel>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel>
          <h2 className="label mb-4">Current map pool</h2>
          <ul className="space-y-3">
            {pool.map((m) => (
              <li key={m.map} className="grid grid-cols-[6rem_1fr_3.5rem] items-center gap-3 text-sm">
                <span>{m.map}</span>
                <span className="relative h-2 bg-panel-2">
                  <span className="absolute inset-y-0 left-1/2 w-px bg-faint" />
                  <span className={`absolute inset-y-0 ${m.win_rate >= 0.5 ? "left-1/2 bg-a" : "right-1/2 bg-b"}`}
                        style={{ width: `${Math.abs(m.win_rate - 0.5) * 100}%` }} />
                </span>
                <span className="num text-right text-mute" title={`${m.maps_played.toFixed(1)} recent maps (weighted)`}>
                  {pct(m.win_rate)}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-xs text-faint">
            Recent win rate on each map, pulled toward the team's overall rate when it has played the map rarely.
          </p>
        </Panel>

        <Panel>
          <h2 className="label mb-3">Recent series</h2>
          <ul className="space-y-2 text-sm">
            {team.recent_form.map((f) => (
              <li key={f.match_id} className="flex items-center justify-between gap-3 border-t border-line pt-2">
                <span className="num text-faint">{shortDate(f.date)}</span>
                <span className="flex-1">
                  vs{" "}
                  {names.has(f.opponent_id) ? (
                    <Link href={`/teams/${f.opponent_id}/`} className="hover:text-a">{names.get(f.opponent_id)}</Link>
                  ) : (
                    <span className="text-mute">a team no longer active</span>
                  )}
                </span>
                <span className={`num ${f.won ? "text-a" : "text-b"}`}>{f.won ? "W" : "L"} {f.score}</span>
              </li>
            ))}
          </ul>
        </Panel>
      </div>
    </div>
  );
}
