import { predictionsWithKeys } from "@/lib/data";
import { SimulatorClient } from "./SimulatorClient";
import { preview } from "@/lib/site";

export const metadata = preview("Series simulator · valo-predict",
  "Run the map veto yourself and see how a pro Valorant series swings.", "/simulator/");

export default function SimulatorPage() {
  return (
    <div className="space-y-6">
      <div>
        <p className="label">Series simulator</p>
        <h1 className="mt-2 text-3xl font-semibold">Run the veto yourself.</h1>
        <p className="mt-2 max-w-2xl text-mute">
          Choose who picks which map, then drag any map's odds to see how the series swings. The map odds come
          from the model; the series maths runs in your browser.
        </p>
      </div>
      <SimulatorClient items={predictionsWithKeys()} />
    </div>
  );
}
