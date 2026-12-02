// Build-time data loading. Runs only on the server (during `next build`), never in the browser.
import { readFileSync } from "node:fs";
import path from "node:path";
import {
  SUPPORTED_MAJOR,
  type Meta,
  type MetricsFile,
  type Prediction,
  type PredictionsFile,
  type ResultsFile,
  type TeamsFile,
} from "./types";

const DATA_DIR = path.join(process.cwd(), "public", "data");

function load<T extends { schema_version: string }>(name: string): T {
  const data = JSON.parse(readFileSync(path.join(DATA_DIR, name), "utf-8")) as T;
  const major = Number(data.schema_version.split(".")[0]);
  if (major !== SUPPORTED_MAJOR) {
    throw new Error(`${name}: schema ${data.schema_version} is not supported (site expects ${SUPPORTED_MAJOR}.x)`);
  }
  return data;
}

export const getPredictions = () => load<PredictionsFile>("predictions.json");
export const getResults = () => load<ResultsFile>("results.json");
export const getTeams = () => load<TeamsFile>("teams.json");
export const getMetrics = () => load<MetricsFile>("metrics.json");
export const getMeta = () => load<Meta>("meta.json");

export type Logo = { logo: string | null; logoLight: string | null };

/** Logos for each team id: `logo` for the dark theme, `logoLight` for the light theme (null: no file). */
export function logoMap(): Record<number, Logo> {
  return Object.fromEntries(getTeams().teams.map((t) => [
    t.team_id, { logo: t.logo ?? null, logoLight: t.logo_light ?? null }]));
}

/** Stable URL key for a prediction: the VLR match id, or mock-N for hypothetical matchups. */
export function predictionKey(p: Prediction, index: number): string {
  return p.match_id !== null ? String(p.match_id) : `mock-${index}`;
}

export function predictionsWithKeys(): { key: string; prediction: Prediction }[] {
  return getPredictions().predictions.map((prediction, i) => ({ key: predictionKey(prediction, i), prediction }));
}
