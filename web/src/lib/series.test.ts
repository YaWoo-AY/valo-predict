import assert from "node:assert/strict";
import { test } from "node:test";
import { likelyVeto, orderedScores, playOrder, scoreDistribution, seriesWinProb, vetoProblem } from "./series.ts";

const close = (a: number, b: number, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("bo3 matches the closed form", () => {
  const [p1, p2, p3] = [0.6, 0.4, 0.7];
  close(seriesWinProb([p1, p2, p3], 3), p1 * p2 + p1 * (1 - p2) * p3 + (1 - p1) * p2 * p3);
});

test("even maps give even series, and distributions sum to one", () => {
  close(seriesWinProb([0.5, 0.5, 0.5, 0.5, 0.5], 5), 0.5);
  const d = scoreDistribution([0.55, 0.45, 0.6, 0.5, 0.52], 5);
  close([...d.values()].reduce((s, x) => s + x, 0), 1);
  assert.deepEqual(orderedScores(d).map((x) => x.score), ["3-0", "3-1", "3-2", "2-3", "1-3", "0-3"]);
});

test("same numbers as the Python side", () => {
  // valo.ratings.series.series_win_prob([0.55, 0.45, 0.6, 0.5, 0.52], 5)
  close(seriesWinProb([0.55, 0.45, 0.6, 0.5, 0.52], 5), 0.54515, 1e-9);
});

test("veto validation and play order", () => {
  const roles = { Ascent: "a", Bind: "b", Haven: "decider", Lotus: "ban", Split: "ban" } as const;
  assert.equal(vetoProblem({ ...roles }, 3), null);
  assert.match(vetoProblem({ ...roles, Lotus: "a" }, 3) ?? "", /Team A needs 1/);
  assert.deepEqual(playOrder({ ...roles }).map((x) => x.map), ["Ascent", "Bind", "Haven"]);
});

test("likely veto is always valid", () => {
  const maps = ["Ascent", "Bind", "Haven", "Lotus", "Split", "Sunset", "Icebox"].map((map, i) => ({
    map, p_selected: 0, picked_by_a: i / 10, picked_by_b: (6 - i) / 10, decider: i === 3 ? 0.9 : 0.1,
    p_a_if_a_picks: 0.6, p_a_if_b_picks: 0.4, p_a_if_decider: 0.5,
  }));
  for (const best_of of [3, 5] as const) assert.equal(vetoProblem(likelyVeto({ maps, best_of }), best_of), null);
  assert.equal(likelyVeto({ maps, best_of: 3 }).Lotus, "decider");
});
