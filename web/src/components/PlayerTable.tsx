import type { PlayerStats } from "@/lib/types";

const one = (x: number | null, suffix = "") => (x === null ? "–" : `${x.toFixed(0)}${suffix}`);

/** Rating colour: clearly above or below an average pro (1.0). */
export const ratingTone = (r: number) => (r >= 1.1 ? "text-a" : r < 0.9 ? "text-b" : "text-ink");

/** One team's player stats. Phones show the core columns; wider screens show everything. */
export function PlayerTable({ players }: { players: PlayerStats[] }) {
  if (!players.length) return <p className="text-sm text-mute">No tier 1 maps in the stats window yet.</p>;
  const th = "label pb-2 pr-3 font-normal text-right";
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr>
            <th className="label pb-2 pr-3 text-left font-normal">Player</th>
            <th className={`${th} hidden sm:table-cell`}>Maps</th>
            <th className={th} title="VLR rating 2.0, average per map">Rating</th>
            <th className={th} title="Average combat score">ACS</th>
            <th className={th} title="Kills / deaths">K/D</th>
            <th className={`${th} hidden md:table-cell`} title="Rounds with a kill, assist, survival or trade">KAST</th>
            <th className={`${th} hidden md:table-cell`} title="Average damage per round">ADR</th>
            <th className={`${th} hidden lg:table-cell`} title="Headshot percentage">HS</th>
            <th className={`${th} hidden lg:table-cell`} title="First kills – first deaths">FK–FD</th>
            <th className="label hidden pb-2 text-left font-normal md:table-cell">Agents</th>
          </tr>
        </thead>
        <tbody>
          {players.map((p) => (
            <tr key={p.player_id} className={`border-t border-line ${p.in_roster ? "" : "text-mute"}`}>
              <td className="py-2 pr-3 font-medium">
                {p.handle}
                {!p.in_roster && <span className="ml-2 text-xs font-normal text-faint" title="Not in the last known lineup">sub / former</span>}
                <div className="text-xs font-normal text-faint sm:hidden">{p.maps} maps · {p.agents.slice(0, 2).join(", ")}</div>
              </td>
              <td className="num hidden py-2 pr-3 text-right text-mute sm:table-cell">{p.maps}</td>
              <td className={`num py-2 pr-3 text-right font-semibold ${ratingTone(p.rating)}`}>{p.rating.toFixed(2)}</td>
              <td className="num py-2 pr-3 text-right">{p.acs.toFixed(0)}</td>
              <td className="num py-2 pr-3 text-right">{p.kd.toFixed(2)}</td>
              <td className="num hidden py-2 pr-3 text-right md:table-cell">{one(p.kast, "%")}</td>
              <td className="num hidden py-2 pr-3 text-right md:table-cell">{one(p.adr)}</td>
              <td className="num hidden py-2 pr-3 text-right lg:table-cell">{one(p.hs_pct, "%")}</td>
              <td className="num hidden py-2 pr-3 text-right lg:table-cell">
                {p.first_kills}–{p.first_deaths}
              </td>
              <td className="hidden py-2 text-mute md:table-cell">{p.agents.join(", ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
