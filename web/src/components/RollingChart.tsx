import { extent, line, scaleLinear, scalePoint } from "d3";
import type { MetricsFile } from "@/lib/types";

type Props = { monthly: MetricsFile["monthly"]; coinFlip: number };

/** 3-month rolling log loss, model vs Elo, with the coin-flip line. Lower is better.
 *  Drawn twice: a wide version, and a narrow one for phones so the labels stay readable. */
export function RollingChart(props: Props) {
  return (
    <>
      <div className="hidden sm:block"><Chart {...props} W={720} H={240} every={3} /></div>
      <div className="sm:hidden"><Chart {...props} W={340} H={210} every={6} /></div>
    </>
  );
}

function Chart({ monthly, coinFlip, W, H, every }: Props & { W: number; H: number; every: number }) {
  const L = 44, R = 12, T = 16, B = 28;
  const months = monthly.map((m) => m.month);
  const x = scalePoint<string>().domain(months).range([L, W - R]);
  const vals = monthly.flatMap((m) => [m.rolling_log_loss_model, m.rolling_log_loss_elo]).concat(coinFlip);
  const [lo, hi] = extent(vals) as [number, number];
  const y = scaleLinear().domain([lo - 0.01, hi + 0.01]).range([H - B, T]).nice();
  const path = (key: "rolling_log_loss_model" | "rolling_log_loss_elo") =>
    line<MetricsFile["monthly"][number]>().x((d) => x(d.month) ?? 0).y((d) => y(d[key]))(monthly) ?? "";
  const ticks = y.ticks(4);
  const xLabels = months.filter((_, i) => i % every === 0);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Rolling log loss, model vs Elo">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className="stroke-line" />
          <text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize={11} className="fill-faint num">{t.toFixed(2)}</text>
        </g>
      ))}
      <line x1={L} x2={W - R} y1={y(coinFlip)} y2={y(coinFlip)} className="stroke-warn" strokeDasharray="4 4" />
      <text x={L + 6} y={y(coinFlip) - 6} textAnchor="start" fontSize={11} className="fill-warn">coin flip</text>
      <path d={path("rolling_log_loss_elo")} fill="none" className="stroke-mute" strokeWidth={1.5} />
      <path d={path("rolling_log_loss_model")} fill="none" className="stroke-a" strokeWidth={2.5} />
      {xLabels.map((m) => (
        <text key={m} x={x(m)} y={H - 8} textAnchor="middle" fontSize={11} className="fill-faint num">{m}</text>
      ))}
    </svg>
  );
}
