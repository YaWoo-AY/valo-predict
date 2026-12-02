"use client";

import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useMemo, useState } from "react";
import { MockBadge, Panel } from "@/components/bits";
import { ScoreBars } from "@/components/ScoreBars";
import { WinBar } from "@/components/WinBar";
import { pct, teamLabel } from "@/lib/format";
import {
  likelyVeto, mapProbForRole, orderedScores, picksPerTeam, playOrder, scoreDistribution, seriesWinProb,
  vetoProblem, type Role,
} from "@/lib/series";
import type { Prediction } from "@/lib/types";

type Item = { key: string; prediction: Prediction };

const ROLE_STYLE: Record<Role, string> = {
  a: "border-a bg-a/15 text-a",
  b: "border-b bg-b/15 text-b",
  decider: "border-mute bg-mute/15 text-ink",
  ban: "border-faint bg-panel-2 text-mute line-through",
};

export function SimulatorClient({ items }: { items: Item[] }) {
  const [key, setKey] = useState(items[0]?.key ?? "");
  // Pre-select the match from ?m=KEY (read on mount: static export has no server-side query).
  useEffect(() => {
    const m = new URLSearchParams(window.location.search).get("m");
    if (m && items.some((i) => i.key === m)) setKey(m);
  }, [items]);

  const pred = items.find((i) => i.key === key)?.prediction;
  if (!pred) return <Panel><p className="text-mute">No matches to simulate yet.</p></Panel>;
  return <Simulator key={key} pred={pred} items={items} selected={key} onSelect={setKey} />;
}

function Simulator({ pred, items, selected, onSelect }: {
  pred: Prediction; items: Item[]; selected: string; onSelect: (k: string) => void;
}) {
  const [roles, setRoles] = useState<Record<string, Role>>(() => likelyVeto(pred));
  const [overrides, setOverrides] = useState<Record<string, number>>({});
  const la = teamLabel(pred.team_a), lb = teamLabel(pred.team_b);
  const k = picksPerTeam(pred.best_of);
  const problem = vetoProblem(roles, pred.best_of)?.replace("Team A", la).replace("Team B", lb) ?? null;
  // In the current model a map's odds depend on who picked it, not on which map it is, so any
  // valid veto gives (almost) the same series odds. Say so rather than imply the veto matters.
  const mapSpread = Math.max(...pred.maps.flatMap((m) => [
    Math.abs(m.p_a_if_a_picks - pred.maps[0].p_a_if_a_picks),
    Math.abs(m.p_a_if_b_picks - pred.maps[0].p_a_if_b_picks),
    Math.abs(m.p_a_if_decider - pred.maps[0].p_a_if_decider)]));
  const order = playOrder(roles);
  const byMap = useMemo(() => Object.fromEntries(pred.maps.map((m) => [m.map, m])), [pred]);

  const probs = order.map(({ map, role }) => overrides[map] ?? mapProbForRole(byMap[map], role));
  const valid = problem === null;
  const pSeries = valid ? seriesWinProb(probs, pred.best_of) : null;
  const scores = valid ? orderedScores(scoreDistribution(probs, pred.best_of)) : [];

  const setRole = (map: string, role: Role) => {
    setRoles((r) => ({ ...r, [map]: role }));
    setOverrides(({ [map]: _drop, ...rest }) => rest);   // a new role resets that map's what-if
  };

  return (
    <div className="space-y-6">
      <Panel>
        <div className="flex flex-wrap items-center gap-3">
          <label className="label" htmlFor="match">Match</label>
          <select id="match" value={selected} onChange={(e) => onSelect(e.target.value)}
                  className="border border-line bg-panel-2 px-3 py-2 text-sm">
            {items.map(({ key, prediction: p }) => (
              <option key={key} value={key}>
                {p.team_a.name} vs {p.team_b.name} · Bo{p.best_of}{p.mock ? " (mock)" : ""}
              </option>
            ))}
          </select>
          {pred.mock && <MockBadge />}
        </div>
      </Panel>

      <div className="grid gap-6 lg:grid-cols-5">
        <Panel className="lg:col-span-3">
          <div className="flex flex-col gap-1 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4">
            <h2 className="label">Veto</h2>
            <span className="text-xs text-mute">
              Each team picks {k} map{k > 1 ? "s" : ""}, one decider, the rest are banned
            </span>
          </div>
          <ul className="mt-4 space-y-2">
            {pred.maps.map((m) => (
              <li key={m.map} className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2">
                <span className="w-24 font-medium">{m.map}</span>
                <div className="flex gap-1.5" role="radiogroup" aria-label={`${m.map} role`}>
                  {([["a", `${la} pick`], ["b", `${lb} pick`], ["decider", "Decider"], ["ban", "Ban"]] as const).map(
                    ([role, text]) => (
                      <button key={role} type="button" role="radio" aria-checked={roles[m.map] === role}
                              onClick={() => setRole(m.map, role)}
                              className={`border px-2.5 py-1 text-xs transition-colors ${
                                roles[m.map] === role ? ROLE_STYLE[role] : "border-line text-mute hover:border-faint"}`}>
                        {text}
                      </button>
                    ))}
                </div>
              </li>
            ))}
          </ul>
          {mapSpread < 0.01 && (
            <p className="mt-4 border-l-2 border-warn/60 pl-3 text-xs text-mute">
              For this match the model rates every map about the same, so the veto hardly changes the odds: teams
              ban their weak maps, which leaves maps both sides are comfortable on. Use <span className="text-ink">What
              if</span> below to try your own read of a map.
            </p>
          )}
          <div className="mt-4 flex flex-wrap gap-3">
            <button type="button" onClick={() => { setRoles(likelyVeto(pred)); setOverrides({}); }}
                    className="border border-line px-3 py-1.5 text-sm text-mute hover:text-ink">
              Most likely veto
            </button>
            {Object.keys(overrides).length > 0 && (
              <button type="button" onClick={() => setOverrides({})}
                      className="border border-line px-3 py-1.5 text-sm text-mute hover:text-ink">
                Reset what-ifs
              </button>
            )}
          </div>
        </Panel>

        <Panel className="lg:col-span-2">
          <h2 className="label mb-3">Series</h2>
          <AnimatePresence mode="wait">
            {valid && pSeries !== null ? (
              <motion.div key="ok" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                <div className="flex justify-between text-sm">
                  <span className="text-a">{pred.team_a.name}</span>
                  <span className="text-b">{pred.team_b.name}</span>
                </div>
                <WinBar pA={pSeries} labelA={pred.team_a.name} labelB={pred.team_b.name} size="lg" />
                <p className="mt-3 text-xs text-mute">
                  Model before the veto: <span className="num text-ink">{pct(pred.p_a_win)}</span> {la}.{" "}
                  {Math.abs(pSeries - pred.p_a_win) < 0.0005 ? (
                    <>This veto: <span className="text-ink">same as the model</span></>
                  ) : (
                    <>This veto: <span className={`num ${pSeries > pred.p_a_win ? "text-a" : "text-b"}`}>
                      {pSeries > pred.p_a_win ? "+" : ""}{((pSeries - pred.p_a_win) * 100).toFixed(1)} pts for {la}
                    </span></>
                  )}
                </p>
                <div className="mt-4">
                  <ScoreBars scores={scores} labelA={la} labelB={lb} compact />
                </div>
              </motion.div>
            ) : (
              <motion.p key="bad" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
                        className="text-sm text-warn">{problem}</motion.p>
            )}
          </AnimatePresence>
        </Panel>
      </div>

      {valid && (
        <Panel>
          <h2 className="label">What if</h2>
          <p className="mt-1 text-xs text-mute">Drag to change {la}'s chance on a map; the series updates live.</p>
          <ol className="mt-4 space-y-4">
            {order.map(({ map, role }, i) => {
              const model = mapProbForRole(byMap[map], role);
              const value = overrides[map] ?? model;
              return (
                <li key={map} className="grid items-center gap-3 sm:grid-cols-[9rem_1fr_7rem]">
                  <span>
                    <span className="num mr-2 text-faint">{i + 1}</span>
                    <span className="font-medium">{map}</span>
                    <span className={`ml-2 text-xs ${role === "a" ? "text-a" : role === "b" ? "text-b" : "text-mute"}`}>
                      {role === "decider" ? "decider" : `${role === "a" ? la : lb} pick`}
                    </span>
                  </span>
                  <input type="range" min={0.05} max={0.95} step={0.01} value={value}
                         aria-label={`${la} win chance on ${map}`}
                         onChange={(e) => setOverrides((o) => ({ ...o, [map]: Number(e.target.value) }))} />
                  <span className="num text-right text-sm">
                    {pct(value)}
                    {overrides[map] !== undefined && <span className="ml-1 text-faint">(model {pct(model)})</span>}
                  </span>
                </li>
              );
            })}
          </ol>
        </Panel>
      )}
    </div>
  );
}
