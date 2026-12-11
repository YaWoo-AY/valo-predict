import { scaleLinear } from "d3";
import type { MetricsFile } from "@/lib/types";
import { Responsive } from "./Responsive";

type Gain = NonNullable<MetricsFile["gain_vs_elo"]>[number];

export const PERIOD_LABEL: Record<Gain["period"], string> = {
  valid: "Jan–Jun 2025",
  test: "Jul 2025 – 2026",
  live: "Live (locked)",
};

/** The series gain over Elo per period: a dot at the average gain and a whisker over its 95%
 *  event-bootstrap interval, against a zero line. Left of zero = the model did better. */
export function GainChart({ gains }: { gains: Gain[] }) {
  if (!gains.length) return null;
  return <Responsive wide={<Chart gains={gains} W={720} L={190} />} narrow={<Chart gains={gains} W={360} L={112} />} />;
}

function Chart({ gains, W, L }: { gains: Gain[]; W: number; L: number }) {
  const R = 20, T = 30, rowH = 44, H = T + rowH * gains.length + 26;
  const lo = Math.min(0, ...gains.map((g) => g.ci_low)), hi = Math.max(0, ...gains.map((g) => g.ci_high));
  const pad = (hi - lo) * 0.08;
  const x = scaleLinear().domain([lo - pad, hi + pad]).range([L, W - R]).nice();
  const ticks = x.ticks(W > 500 ? 6 : 3);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img"
         aria-label="Series gain over Elo per period, with 95% intervals; left of zero means the model did better">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={T - 6} y2={H - 26} className="stroke-line" />
          <text x={x(t)} y={H - 8} textAnchor="middle" fontSize={11} className="fill-faint num">
            {t === 0 ? "0" : t.toFixed(3)}
          </text>
        </g>
      ))}
      <line x1={x(0)} x2={x(0)} y1={T - 14} y2={H - 26} className="stroke-mute" strokeDasharray="4 4" />
      <text x={x(0) - 6} y={T - 16} textAnchor="end" fontSize={11} className="fill-a">← model better</text>
      <text x={x(0) + 6} y={T - 16} textAnchor="start" fontSize={11} className="fill-mute">Elo better →</text>
      {gains.map((g, i) => {
        const y = T + rowH * i + rowH / 2;
        return (
          <g key={g.period}>
            <text x={0} y={y - 2} fontSize={12} className="fill-ink">{PERIOD_LABEL[g.period]}</text>
            <text x={0} y={y + 13} fontSize={11} className="fill-faint num">{g.n_series} series{W > 500 ? ` · ${g.n_events} events` : ""}</text>
            <line x1={x(g.ci_low)} x2={x(g.ci_high)} y1={y} y2={y} className="stroke-a" strokeWidth={2} />
            <line x1={x(g.ci_low)} x2={x(g.ci_low)} y1={y - 6} y2={y + 6} className="stroke-a" strokeWidth={2} />
            <line x1={x(g.ci_high)} x2={x(g.ci_high)} y1={y - 6} y2={y + 6} className="stroke-a" strokeWidth={2} />
            <circle cx={x(g.gain)} cy={y} r={5} className="fill-a" />
          </g>
        );
      })}
    </svg>
  );
}
