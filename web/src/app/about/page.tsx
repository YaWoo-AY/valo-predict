import { Panel } from "@/components/bits";
import { getMeta } from "@/lib/data";
import { preview } from "@/lib/site";

export const metadata = preview("Method · valo-predict",
  "How the odds are made: data, Elo, the map model, the veto model and the series simulation.", "/about/");

export default function AboutPage() {
  const meta = getMeta();
  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <p className="label">Method</p>
        <h1 className="mt-2 text-3xl font-semibold">How the odds are made.</h1>
      </div>
      <Panel>
        <ol className="list-decimal space-y-4 pl-5 text-mute marker:text-faint">
          <li><span className="text-ink">Data.</span> Every VCT partnered-league and international match since
            2023, map by map and round by round, from VLR.gg.</li>
          <li><span className="text-ink">Map model.</span> A logistic regression predicts each map from team
            strength (an Elo rating), player ratings of the five players, who picked the map, rest and experience.
            Every feature is computed only from earlier matches.</li>
          <li><span className="text-ink">Veto model.</span> Each team's recent ban and pick habits, limited to
            the maps in the current pool, following the format's rules (including the upper-bracket team's two
            bans in a grand final).</li>
          <li><span className="text-ink">Series odds.</span> Every possible veto is weighted by how likely it is,
            and the series odds are averaged over all of them, exactly.</li>
          <li><span className="text-ink">Honest scoring.</span> The model is refitted month by month and only
            ever predicts matches after its training data. Changes are chosen on 2024–mid 2025 and confirmed on
            matches from 2027 on, which no version had seen when it was frozen.</li>
        </ol>
      </Panel>
      <Panel>
        <h2 className="label mb-3">Known limits</h2>
        <ul className="list-disc space-y-2 pl-5 text-mute">
          <li>Teams new to the league (promotion, play-ins) are the weakest spot: the model has little history for them.</li>
          <li>Map choice adds little: teams ban their weak maps, so the maps that get played are ones both teams are comfortable on.</li>
          <li>Pro Valorant is noisy. A 70% favourite loses about three times in ten.</li>
        </ul>
      </Panel>
      <p className="text-xs text-faint">
        Model {meta.model_version}. Frozen versions: {meta.frozen_versions.join(", ")}. Data format v{meta.schema_version}.
      </p>
    </div>
  );
}
