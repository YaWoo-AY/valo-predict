"use client";

import { motion } from "framer-motion";
import { pct } from "@/lib/format";

/** Two-sided probability bar: team A (mint) from the left, team B (coral) from the right. */
export function WinBar({ pA, labelA, labelB, size = "md" }: { pA: number; labelA: string; labelB: string; size?: "md" | "lg" }) {
  const h = size === "lg" ? "h-3" : "h-2";
  const text = size === "lg" ? "text-3xl" : "text-xl";
  return (
    <div>
      <div className={`flex items-baseline justify-between num ${text} font-semibold`}>
        <motion.span key={`a-${pA}`} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className="text-a">
          {pct(pA)}
        </motion.span>
        <motion.span key={`b-${pA}`} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className="text-b">
          {pct(1 - pA)}
        </motion.span>
      </div>
      <div className={`mt-2 flex ${h} w-full overflow-hidden bg-panel-2`} role="img"
           aria-label={`${labelA} ${pct(pA)}, ${labelB} ${pct(1 - pA)}`}>
        <motion.div className="bg-a" initial={{ width: "50%" }} animate={{ width: `${pA * 100}%` }}
                    transition={{ type: "spring", stiffness: 120, damping: 20 }} />
        <div className="w-0.5 bg-bg" />
        <motion.div className="bg-b flex-1" />
      </div>
    </div>
  );
}
