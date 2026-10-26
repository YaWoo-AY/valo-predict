// Series maths for the client-side simulator. Mirrors src/valo/ratings/series.py.
import type { MapOutlook, Prediction } from "./types";

export type Role = "a" | "b" | "decider" | "ban";

/** Probability of each final score, maps played in order; mapProbs[i] = P(team A wins map i). */
export function scoreDistribution(mapProbs: number[], bestOf: number): Map<string, number> {
  const need = Math.floor(bestOf / 2) + 1;
  let states = new Map<string, number>([["0-0", 1]]);
  const done = new Map<string, number>();
  for (const p of mapProbs) {
    const next = new Map<string, number>();
    for (const [key, q] of states) {
      const [a, b] = key.split("-").map(Number);
      for (const [a2, b2, w] of [[a + 1, b, p], [a, b + 1, 1 - p]] as const) {
        const k = `${a2}-${b2}`;
        const target = a2 === need || b2 === need ? done : next;
        target.set(k, (target.get(k) ?? 0) + q * w);
      }
    }
    states = next;
  }
  return done;
}

export function seriesWinProb(mapProbs: number[], bestOf: number): number {
  const need = Math.floor(bestOf / 2) + 1;
  let total = 0;
  for (const [k, q] of scoreDistribution(mapProbs, bestOf)) if (Number(k.split("-")[0]) === need) total += q;
  return total;
}

/** Scores ordered from team A's best result to its worst: 2-0, 2-1, 1-2, 0-2. */
export function orderedScores(dist: Map<string, number>): { score: string; p: number }[] {
  return [...dist.entries()]
    .map(([score, p]) => ({ score, p, a: Number(score.split("-")[0]), b: Number(score.split("-")[1]) }))
    .sort((x, y) => y.a - y.b - (x.a - x.b) || y.a - x.a)
    .map(({ score, p }) => ({ score, p }));
}

export const picksPerTeam = (bestOf: number) => (bestOf - 1) / 2;

/** Is this assignment a complete veto for the format? Returns a problem description, or null if valid. */
export function vetoProblem(roles: Record<string, Role>, bestOf: number): string | null {
  const count = (r: Role) => Object.values(roles).filter((x) => x === r).length;
  const k = picksPerTeam(bestOf);
  if (count("a") !== k) return `Team A needs ${k} pick${k > 1 ? "s" : ""} (has ${count("a")})`;
  if (count("b") !== k) return `Team B needs ${k} pick${k > 1 ? "s" : ""} (has ${count("b")})`;
  if (count("decider") !== 1) return `Choose exactly one decider (has ${count("decider")})`;
  return null;
}

/** Play order: picks alternate starting with team A, the decider last. */
export function playOrder(roles: Record<string, Role>): { map: string; role: Exclude<Role, "ban"> }[] {
  const a = Object.keys(roles).filter((m) => roles[m] === "a");
  const b = Object.keys(roles).filter((m) => roles[m] === "b");
  const order: { map: string; role: Exclude<Role, "ban"> }[] = [];
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    if (a[i]) order.push({ map: a[i], role: "a" });
    if (b[i]) order.push({ map: b[i], role: "b" });
  }
  const decider = Object.keys(roles).find((m) => roles[m] === "decider");
  if (decider) order.push({ map: decider, role: "decider" });
  return order;
}

export function mapProbForRole(m: MapOutlook, role: Exclude<Role, "ban">): number {
  return role === "a" ? m.p_a_if_a_picks : role === "b" ? m.p_a_if_b_picks : m.p_a_if_decider;
}

/** The single most likely veto: decider first, then each team's likeliest picks. */
export function likelyVeto(pred: Pick<Prediction, "maps" | "best_of">): Record<string, Role> {
  const roles: Record<string, Role> = Object.fromEntries(pred.maps.map((m) => [m.map, "ban" as Role]));
  const k = picksPerTeam(pred.best_of);
  const free = () => pred.maps.filter((m) => roles[m.map] === "ban");
  const take = (key: "decider" | "picked_by_a" | "picked_by_b", role: Role, n: number) => {
    for (const m of [...free()].sort((x, y) => y[key] - x[key]).slice(0, n)) roles[m.map] = role;
  };
  take("decider", "decider", 1);
  for (let i = 0; i < k; i++) {
    take("picked_by_a", "a", 1);
    take("picked_by_b", "b", 1);
  }
  return roles;
}
