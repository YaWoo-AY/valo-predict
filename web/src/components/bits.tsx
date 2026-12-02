import Link from "next/link";
import type { Prediction, Reason } from "@/lib/types";
import { REGION_LABEL, teamLabel } from "@/lib/format";
import { TeamLogo } from "./TeamLogo";

export function MockBadge() {
  return (
    <span className="label rounded-sm border border-warn/50 px-1.5 py-0.5 text-warn" title="Hypothetical matchup used while building the site">
      mock
    </span>
  );
}

export function Panel({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return <section className={`cut border border-line bg-panel p-5 ${className}`}>{children}</section>;
}

/** Team name; links to the team page when one exists (a brand-new team may not have one yet). */
export function TeamName({ team, side, linkable = false, logo }: {
  team: Prediction["team_a"]; side: "a" | "b"; linkable?: boolean; logo?: { logo: string | null; logoLight: string | null };
}) {
  const cls = `text-lg font-semibold ${side === "a" ? "text-a" : "text-b"}`;
  return (
    <div className={`flex items-center gap-3 ${side === "b" ? "flex-row-reverse text-right" : ""}`}>
      <span className="hidden sm:inline-flex"><TeamLogo {...logo} name={team.name} tag={team.tag} size="lg" /></span>
      <span className="inline-flex sm:hidden"><TeamLogo {...logo} name={team.name} tag={team.tag} size="md" /></span>
      <div>
        {linkable ? (
          <Link href={`/teams/${team.team_id}/`} className={`${cls} hover:underline`}>{team.name}</Link>
        ) : (
          <div className={cls}>{team.name}</div>
        )}
        <div className="label">{team.region ? REGION_LABEL[team.region] : "International"}</div>
      </div>
    </div>
  );
}

export function Reasons({ reasons, pred }: { reasons: Reason[]; pred: Prediction }) {
  if (!reasons.length) return <p className="text-sm text-mute">No strong single factor: this one is close.</p>;
  const max = Math.max(...reasons.map((r) => r.log_odds));
  return (
    <ul className="space-y-3">
      {reasons.map((r) => {
        const isA = r.team_id === pred.team_a.team_id;
        const team = isA ? pred.team_a : pred.team_b;
        return (
          <li key={r.feature} className="flex items-center gap-3">
            <span className={`h-2 shrink-0 ${isA ? "bg-a" : "bg-b"}`} style={{ width: `${8 + 64 * (r.log_odds / max)}px` }} />
            <span className="text-sm">
              <span className={isA ? "text-a" : "text-b"}>{teamLabel(team)}</span>
              <span className="text-mute">: {r.factor}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}
