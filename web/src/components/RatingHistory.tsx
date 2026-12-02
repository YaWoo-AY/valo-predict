import { area, extent, line, scaleLinear, scaleUtc } from "d3";

type Points = { date: string; rating: number }[];

/** Month-end Elo rating over time, with the 1500 starting level as a reference line.
 *  Drawn twice: a wide version, and a narrow one for phones so the labels stay readable. */
export function RatingHistory({ points }: { points: Points }) {
  if (points.length < 2) return <p className="text-sm text-mute">Not enough history yet.</p>;
  return (
    <>
      <div className="hidden sm:block"><Chart points={points} W={720} H={220} xTicks={6} /></div>
      <div className="sm:hidden"><Chart points={points} W={340} H={190} xTicks={3} /></div>
    </>
  );
}

function Chart({ points, W, H, xTicks }: { points: Points; W: number; H: number; xTicks: number }) {
  const L = 44, R = 12, T = 12, B = 26;
  const data = points.map((p) => ({ d: new Date(p.date), r: p.rating }));
  // UTC throughout: dates in the data are UTC, and local-time ticks drift across a day boundary.
  const x = scaleUtc().domain(extent(data, (p) => p.d) as [Date, Date]).range([L, W - R]);
  const [lo, hi] = extent(data, (p) => p.r) as [number, number];
  const y = scaleLinear().domain([Math.min(lo, 1500) - 15, Math.max(hi, 1500) + 15]).range([H - B, T]).nice();
  const path = line<(typeof data)[number]>().x((p) => x(p.d)).y((p) => y(p.r))(data) ?? "";
  const fill = area<(typeof data)[number]>().x((p) => x(p.d)).y0(y(1500)).y1((p) => y(p.r))(data) ?? "";
  const last = data[data.length - 1];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`Rating history, now ${last.r.toFixed(0)}`}>
      {y.ticks(4).map((t) => (
        <g key={t}>
          <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className="stroke-line" />
          <text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize={11} className="fill-faint num">{t}</text>
        </g>
      ))}
      <line x1={L} x2={W - R} y1={y(1500)} y2={y(1500)} className="stroke-faint" strokeDasharray="3 4" />
      <path d={fill} className="fill-a" opacity={0.08} />
      <path d={path} fill="none" className="stroke-a" strokeWidth={2.5} />
      <circle cx={x(last.d)} cy={y(last.r)} r={4} className="fill-a" />
      {x.ticks(xTicks).map((t) => (
        <text key={t.toISOString()} x={x(t)} y={H - 6} textAnchor="middle" fontSize={11} className="fill-faint num">
          {x.tickFormat(xTicks)(t)}
        </text>
      ))}
    </svg>
  );
}
