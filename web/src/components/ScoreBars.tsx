import { scaleBand, scaleLinear } from "d3";
import { pct } from "@/lib/format";

type Props = {
  scores: { score: string; p: number }[];
  labelA: string;
  labelB: string;
  /** For narrow panels: a smaller drawing area, so the text renders larger relative to it. */
  compact?: boolean;
};

/** Series score distribution, team A's wins on the left (mint), team B's on the right (coral).
 *  Phones always get the compact drawing, so the labels stay readable. */
export function ScoreBars({ compact = false, ...props }: Props) {
  if (compact) return <Bars {...props} compact />;
  return (
    <>
      <div className="hidden sm:block"><Bars {...props} /></div>
      <div className="sm:hidden"><Bars {...props} compact /></div>
    </>
  );
}

function Bars({ scores, labelA, labelB, compact = false }: Props) {
  const W = compact ? 380 : 560, H = compact ? 170 : 190, top = 24, bottom = 40;
  const x = scaleBand<string>().domain(scores.map((s) => s.score)).range([0, W]).padding(0.28);
  // Scale to the data (with headroom for the labels) so six ~17% bars in a Bo5 are still readable.
  const y = scaleLinear().domain([0, Math.max(0.05, ...scores.map((s) => s.p)) * 1.15]).range([H - bottom, top]);
  const best = scores.reduce((m, s) => (s.p > m.p ? s : m), scores[0]);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img"
         aria-label={`Score distribution, most likely ${best?.score}`}>
      {scores.map((s) => {
        const [a, b] = s.score.split("-").map(Number);
        const aWins = a > b;
        const bx = x(s.score) ?? 0;
        return (
          <g key={s.score}>
            <rect x={bx} y={y(s.p)} width={x.bandwidth()} height={y(0) - y(s.p)}
                  className={aWins ? "fill-a" : "fill-b"} opacity={s === best ? 1 : 0.55} />
            <text x={bx + x.bandwidth() / 2} y={y(s.p) - 6} textAnchor="middle" className="fill-ink num" fontSize={13}>
              {pct(s.p)}
            </text>
            <text x={bx + x.bandwidth() / 2} y={H - bottom + 18} textAnchor="middle" className="fill-mute num" fontSize={12}>
              {aWins ? `${a}-${b}` : `${b}-${a}`}
            </text>
            <text x={bx + x.bandwidth() / 2} y={H - bottom + 33} textAnchor="middle"
                  className={aWins ? "fill-a" : "fill-b"} fontSize={10}>
              {aWins ? labelA : labelB}
            </text>
          </g>
        );
      })}
      <line x1={0} x2={W} y1={y(0)} y2={y(0)} className="stroke-line" />
    </svg>
  );
}
