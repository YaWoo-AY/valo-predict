// Build-time data loading. Runs only on the server (during `next build`), never in the browser.
import { readFileSync, statSync } from "node:fs";
import path from "node:path";
import {
  SUPPORTED_MAJOR,
  type Meta,
  type MetricsFile,
  type Prediction,
  type PredictionsFile,
  type ResultsFile,
  type Team,
  type TeamsFile,
} from "./types";

const DATA_DIR = path.join(process.cwd(), "public", "data");

// Each file is parsed once and reused by every page (a build renders one page per team and match),
// and parsed again only if it changes on disk, so `next dev` still picks up a fresh export.
const cache = new Map<string, { mtime: number; data: unknown }>();

// Lookups built from a file ("teams.json", "teams.json:logos"), rebuilt only when that file is re-read.
const derived = new Map<string, unknown>();

function derive<T>(name: string, build: () => T): T {
  if (!derived.has(name)) derived.set(name, build());
  return derived.get(name) as T;
}

function load<T extends { schema_version: string }>(name: string): T {
  const file = path.join(DATA_DIR, name);
  const mtime = statSync(file).mtimeMs;
  const hit = cache.get(name);
  if (hit && hit.mtime === mtime) return hit.data as T;
  const data = JSON.parse(readFileSync(file, "utf-8")) as T;
  const major = Number(data.schema_version.split(".")[0]);
  if (major !== SUPPORTED_MAJOR) {
    throw new Error(`${name}: schema ${data.schema_version} is not supported (site expects ${SUPPORTED_MAJOR}.x)`);
  }
  cache.set(name, { mtime, data });
  for (const key of [...derived.keys()]) if (key.split(":")[0] === name) derived.delete(key);
  return data;
}

export const getPredictions = () => load<PredictionsFile>("predictions.json");
export const getResults = () => load<ResultsFile>("results.json");
export const getTeams = () => load<TeamsFile>("teams.json");
export const getMetrics = () => load<MetricsFile>("metrics.json");
export const getMeta = () => load<Meta>("meta.json");

/** A team by id (a number or a URL segment), or undefined. */
export function teamById(id: number | string): Team | undefined {
  const teams = getTeams();
  return derive("teams.json", () => new Map(teams.teams.map((t) => [String(t.team_id), t]))).get(String(id));
}

export type Logo = { logo: string | null; logoLight: string | null };

/** Logos for each team id: `logo` for the dark theme, `logoLight` for the light theme (null: no file). */
export function logoMap(): Record<number, Logo> {
  const teams = getTeams();
  return derive("teams.json:logos", () => Object.fromEntries(teams.teams.map((t) => [
    t.team_id, { logo: t.logo ?? null, logoLight: t.logo_light ?? null }])));
}

/** Stable URL key for a prediction: the VLR match id, or mock-N for hypothetical matchups. */
export function predictionKey(p: Prediction, index: number): string {
  return p.match_id !== null ? String(p.match_id) : `mock-${index}`;
}

export function predictionsWithKeys(): { key: string; prediction: Prediction }[] {
  return getPredictions().predictions.map((prediction, i) => ({ key: predictionKey(prediction, i), prediction }));
}
