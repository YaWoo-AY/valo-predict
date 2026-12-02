import Link from "next/link";
import { notFound } from "next/navigation";
import { MapOutlook } from "@/components/MapOutlook";
import { MockBadge, Panel, Reasons, TeamName } from "@/components/bits";
import { ScoreBars } from "@/components/ScoreBars";
import { WinBar } from "@/components/WinBar";
import { getTeams, logoMap, predictionsWithKeys } from "@/lib/data";
import { dateTime, shortDate, teamLabel } from "@/lib/format";
import { preview } from "@/lib/site";

export function generateStaticParams() {
  const items = predictionsWithKeys();
  // Static export needs at least one page per dynamic route; "none" renders the not-found state.
  return items.length ? items.map(({ key }) => ({ id: key })) : [{ id: "none" }];
}

export async function generateMetadata({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const p = predictionsWithKeys().find((i) => i.key === id)?.prediction;
  if (!p) return { title: "Match · valo-predict" };
  const a = p.team_a.name, b = p.team_b.name;
  const fav = p.p_a_win >= 0.5 ? a : b;
  const chance = Math.round(100 * Math.max(p.p_a_win, 1 - p.p_a_win));
  return preview(`${a} vs ${b} · valo-predict`,
    `${p.mock ? "Hypothetical matchup. " : ""}${fav} ${chance}% to win the Bo${p.best_of}, before the veto. Score odds, likely maps and the reasons behind the pick.`,
    `/match/${id}/`);
}

export default async function MatchPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const item = predictionsWithKeys().find((i) => i.key === id);
  if (!item) notFound();
  const p = item.prediction;
  const la = teamLabel(p.team_a), lb = teamLabel(p.team_b);
  const teams = getTeams().teams;
  const known = new Set(teams.map((t) => t.team_id));
  const logos = logoMap();

  return (
    <div className="space-y-6">
      <Link href="/" className="text-sm text-mute hover:text-ink">← Upcoming</Link>

      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="label">{p.event ?? "VCT"}{p.stage ? ` · ${p.stage}` : ""} · Bo{p.best_of}</span>
          {p.mock ? <MockBadge /> : <span className="label">{dateTime(p.date)}</span>}
        </div>
        <div className="mt-5 flex items-start justify-between gap-6">
          <TeamName team={p.team_a} side="a" linkable={known.has(p.team_a.team_id)} logo={logos[p.team_a.team_id]} />
          <TeamName team={p.team_b} side="b" linkable={known.has(p.team_b.team_id)} logo={logos[p.team_b.team_id]} />
        </div>
        <div className="mt-4">
          <WinBar pA={p.p_a_win} labelA={p.team_a.name} labelB={p.team_b.name} size="lg" />
        </div>
        <p className="mt-3 text-xs text-faint">
          Before the veto: averaged over every possible veto, weighted by each team's ban and pick habits.
          Locked {shortDate(p.locked_at)}.
        </p>
      </Panel>

      <div className="grid gap-6 lg:grid-cols-5">
        <Panel className="lg:col-span-3">
          <h2 className="label mb-3">Series score</h2>
          <ScoreBars scores={p.scores} labelA={la} labelB={lb} />
        </Panel>
        <Panel className="lg:col-span-2">
          <h2 className="label mb-4">Why</h2>
          <Reasons reasons={p.reasons} pred={p} />
          <Link href={`/simulator/?m=${item.key}`}
                className="mt-6 inline-block border border-a/60 px-3 py-2 text-sm text-a hover:bg-a/10">
            Change the veto in the simulator →
          </Link>
        </Panel>
      </div>

      <Panel>
        <h2 className="label mb-4">Map pool</h2>
        <MapOutlook maps={p.maps} labelA={la} labelB={lb} />
      </Panel>
    </div>
  );
}
