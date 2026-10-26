import { scaleLinear } from "d3";
import { pct } from "@/lib/format";
import type { MapOutlook as MapRow } from "@/lib/types";

/**
 * One row per map in the pool. Left: how likely the map is to be played, split by who
 * picks it. Right: team A's win chance on that map depending on who picked it.
 */
export function MapOutlook({ maps, labelA, labelB }: { maps: MapRow[]; labelA: string; labelB: string }) {
  const sel = scaleLinear().domain([0, 1]).range([0, 100]);
  // Symmetric around 50%, wide enough for the most lopsided map (at least 40-60%), so small
  // differences between pickers are visible instead of piling up in the middle.
  const spread = Math.max(0.1, ...maps.flatMap((m) =>
    [m.p_a_if_a_picks, m.p_a_if_b_picks, m.p_a_if_decider].map((p) => Math.abs(p - 0.5) + 0.03)));
  const lo = Math.max(0, 0.5 - spread), hi = Math.min(1, 0.5 + spread);
  const win = scaleLinear().domain([lo, hi]).range([0, 100]).clamp(true);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <thead>
          <tr className="text-left">
            <th className="label pb-3 font-normal">Map</th>
            <th className="label pb-3 font-normal">Chance it is played</th>
            <th className="label pb-3 font-normal">{labelA} win chance by who picks</th>
          </tr>
        </thead>
        <tbody>
          {maps.map((m) => (
            <tr key={m.map} className="border-t border-line">
              <td className="py-3 pr-4 font-medium">{m.map}</td>
              <td className="py-3 pr-6">
                <div className="flex items-center gap-3">
                  <div className="flex h-2 w-40 overflow-hidden bg-panel-2" title={
                    `${labelA} pick ${pct(m.picked_by_a)} · ${labelB} pick ${pct(m.picked_by_b)} · decider ${pct(m.decider)}`}>
                    <div className="bg-a" style={{ width: `${sel(m.picked_by_a)}%` }} />
                    <div className="bg-b" style={{ width: `${sel(m.picked_by_b)}%` }} />
                    <div className="bg-mute" style={{ width: `${sel(m.decider)}%` }} />
                  </div>
                  <span className="num text-mute">{pct(m.p_selected)}</span>
                </div>
              </td>
              <td className="py-3">
                <div className="relative h-5 w-56">
                  <div className="absolute top-1/2 h-px w-full bg-line" />
                  <div className="absolute top-0 h-5 w-px bg-faint" style={{ left: `${win(0.5)}%` }} title="50%" />
                  {([["A", m.p_a_if_a_picks, "bg-a"], ["B", m.p_a_if_b_picks, "bg-b"], ["D", m.p_a_if_decider, "bg-mute"]] as const)
                    .map(([k, p, cls]) => (
                      <div key={k} className={`absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rotate-45 ${cls}`}
                           style={{ left: `${win(p)}%` }}
                           title={`${k === "A" ? labelA + " picks" : k === "B" ? labelB + " picks" : "decider"}: ${pct(p)}`} />
                    ))}
                </div>
                <div className="num mt-1 flex w-56 justify-between text-[11px] text-faint">
                  <span>{pct(lo)}</span><span>50%</span><span>{pct(hi)}</span>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 flex flex-wrap gap-4 text-xs text-mute">
        <span><i className="mr-1.5 inline-block h-2 w-2 bg-a" />{labelA} picks</span>
        <span><i className="mr-1.5 inline-block h-2 w-2 bg-b" />{labelB} picks</span>
        <span><i className="mr-1.5 inline-block h-2 w-2 bg-mute" />decider</span>
      </p>
    </div>
  );
}
