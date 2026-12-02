"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { Panel } from "@/components/bits";
import { ratingTone } from "@/components/PlayerTable";
import { TeamLogo } from "@/components/TeamLogo";
import { REGION_LABEL } from "@/lib/format";
import type { PlayerStats, Region } from "@/lib/types";

export type Row = PlayerStats & {
  team_id: number; team: string; team_tag: string | null; region: Region | null; logo: string | null; logo_light: string | null;
};

type Key = "rating" | "acs" | "kd" | "kast" | "adr" | "hs_pct" | "fk" | "maps";

const COLUMNS: { key: Key; label: string; title: string; show: string; fmt: (r: Row) => string }[] = [
  { key: "maps", label: "Maps", title: "Tier 1 maps in the window", show: "hidden sm:table-cell", fmt: (r) => String(r.maps) },
  { key: "rating", label: "Rating", title: "VLR rating 2.0, average per map", show: "", fmt: (r) => r.rating.toFixed(2) },
  { key: "acs", label: "ACS", title: "Average combat score", show: "", fmt: (r) => r.acs.toFixed(0) },
  { key: "kd", label: "K/D", title: "Kills / deaths", show: "hidden sm:table-cell", fmt: (r) => r.kd.toFixed(2) },
  { key: "kast", label: "KAST", title: "Rounds with a kill, assist, survival or trade", show: "hidden md:table-cell", fmt: (r) => (r.kast === null ? "–" : `${r.kast.toFixed(0)}%`) },
  { key: "adr", label: "ADR", title: "Average damage per round", show: "hidden md:table-cell", fmt: (r) => (r.adr === null ? "–" : r.adr.toFixed(0)) },
  { key: "hs_pct", label: "HS", title: "Headshot percentage", show: "hidden lg:table-cell", fmt: (r) => (r.hs_pct === null ? "–" : `${r.hs_pct.toFixed(0)}%`) },
  { key: "fk", label: "FK/map", title: "First kills per map (first deaths in brackets)", show: "hidden lg:table-cell", fmt: (r) => `${(r.first_kills / r.maps).toFixed(1)} (${(r.first_deaths / r.maps).toFixed(1)})` },
];

const value = (r: Row, k: Key) => (k === "fk" ? r.first_kills / r.maps : (r[k] ?? -1));
const REGIONS: (Region | "all")[] = ["all", "americas", "emea", "pacific", "china"];

export function PlayersClient({ rows }: { rows: Row[] }) {
  const [sort, setSort] = useState<Key>("rating");
  const [region, setRegion] = useState<Region | "all">("all");
  const shown = useMemo(
    () => rows.filter((r) => region === "all" || r.region === region).sort((a, b) => value(b, sort) - value(a, sort)),
    [rows, sort, region]);

  if (!rows.length) {
    return <Panel><p className="text-mute">No player stats in the data yet.</p></Panel>;
  }
  return (
    <Panel>
      <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="Region">
        {REGIONS.map((r) => (
          <button key={r} type="button" onClick={() => setRegion(r)} aria-pressed={region === r}
                  className={`border px-3 py-1 text-sm transition-colors ${
                    region === r ? "border-a/60 bg-a/10 text-a" : "border-line text-mute hover:text-ink"}`}>
            {r === "all" ? "All regions" : REGION_LABEL[r]}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr>
              <th className="label pb-2 pr-3 text-left font-normal">#</th>
              <th className="label pb-2 pr-3 text-left font-normal">Player</th>
              {COLUMNS.map((c) => (
                <th key={c.key} className={`pb-2 pr-3 text-right font-normal ${c.show}`}
                    aria-sort={sort === c.key ? "descending" : undefined}>
                  <button type="button" onClick={() => setSort(c.key)} title={c.title}
                          className={`label hover:text-ink ${sort === c.key ? "text-a" : ""}`}>
                    {c.label}{sort === c.key ? " ↓" : ""}
                  </button>
                </th>
              ))}
              <th className="label hidden pb-2 text-left font-normal xl:table-cell">Agents</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r, i) => (
              <tr key={`${r.player_id}-${r.team_id}`} className="border-t border-line">
                <td className="num py-2 pr-3 text-faint">{i + 1}</td>
                <td className="py-2 pr-3">
                  <span className="font-medium">{r.handle}</span>
                  <Link href={`/teams/${r.team_id}/`} className="mt-0.5 flex items-center gap-1.5 text-xs text-mute hover:text-a">
                    <TeamLogo logo={r.logo} logoLight={r.logo_light} name={r.team} tag={r.team_tag} size="xs" />
                    {r.team}
                  </Link>
                </td>
                {COLUMNS.map((c) => (
                  <td key={c.key} className={`num py-2 pr-3 text-right ${c.show} ${
                    c.key === "rating" ? `font-semibold ${ratingTone(r.rating)}` : sort === c.key ? "text-ink" : "text-mute"}`}>
                    {c.fmt(r)}
                  </td>
                ))}
                <td className="hidden py-2 text-mute xl:table-cell">{r.agents.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
