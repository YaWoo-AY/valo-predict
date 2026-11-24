// Types for the JSON files in public/data (format v1.1, see ../../README.md).
// They mirror src/valo/export/schemas.py on the Python side.

export const SUPPORTED_MAJOR = 1;

export type Region = "americas" | "emea" | "pacific" | "china";

export interface TeamBrief {
  team_id: number;
  name: string;
  tag: string | null;
  region: Region | null;
}

export interface Reason {
  team_id: number;
  factor: string;
  feature: string;
  log_odds: number;
}

export interface MapOutlook {
  map: string;
  p_selected: number;
  picked_by_a: number;
  picked_by_b: number;
  decider: number;
  p_a_if_a_picks: number;
  p_a_if_b_picks: number;
  p_a_if_decider: number;
}

export interface ScoreProb {
  score: string; // "a-b" from team A's side
  p: number;
}

export interface Prediction {
  match_id: number | null;
  date: string;
  event: string | null;
  stage: string | null;
  best_of: 1 | 3 | 5;
  veto_format: string;
  team_a: TeamBrief;
  team_b: TeamBrief;
  p_a_win: number;
  scores: ScoreProb[];
  map_pool: string[];
  maps: MapOutlook[];
  reasons: Reason[];
  post_veto: Record<string, unknown> | null;
  locked_at: string;
  mock: boolean;
}

export interface PredictionsFile {
  schema_version: string;
  generated_at: string;
  predictions: Prediction[];
}

export interface Result {
  match_id: number;
  date: string;
  event: string | null;
  stage: string | null;
  best_of: number;
  team_a: TeamBrief;
  team_b: TeamBrief;
  p_a_win: number;
  p_a_win_elo: number | null;
  predicted_scores: ScoreProb[];
  score: string;
  winner_id: number;
  favourite_won: boolean;
  log_loss: number;
  period: "valid" | "test" | "live";
  source: "backtest" | "live";
}

export interface ResultsFile {
  schema_version: string;
  generated_at: string;
  results: Result[];
}

export interface Team {
  team_id: number;
  name: string;
  tag: string | null;
  region: Region | null;
  rating: number;
  rating_rank: number;
  maps_played: number;
  reliable: boolean;
  last_played: string | null;
  rating_history: { date: string; rating: number }[];
  map_pool: { map: string; maps_played: number; win_rate: number }[];
  roster: { player_id: number; handle: string }[];
  recent_form: { match_id: number; date: string; opponent_id: number; won: boolean; score: string }[];
}

export interface TeamsFile {
  schema_version: string;
  generated_at: string;
  teams: Team[];
}

export interface Summary {
  n: number;
  log_loss: number;
  brier: number;
  accuracy: number;
  ece: number;
}

export interface MetricsFile {
  schema_version: string;
  generated_at: string;
  coin_flip_log_loss: number;
  periods: {
    period: "valid" | "test";
    spent: boolean;
    model_series: Summary;
    elo_series: Summary;
    model_map: Summary;
    elo_map: Summary;
  }[];
  monthly: {
    month: string;
    n_series: number;
    log_loss_model: number;
    log_loss_elo: number;
    rolling_log_loss_model: number;
    rolling_log_loss_elo: number;
  }[];
  calibration_series: { lo: number; hi: number; n: number; mean_pred: number; observed: number }[];
  record_vs_elo: { series_where_favourites_differ: number; model_right: number; elo_right: number };
  /** Added in 1.1: the live track record (predictions locked before each match). */
  live?: {
    n: number;
    void: number;
    pending: number;
    model: Summary | null;
    elo: Summary | null;
    since: string | null;
  } | null;
}

export interface Meta {
  schema_version: string;
  generated_at: string;
  model_version: string;
  frozen_versions: string[];
  data_cutoff: string | null;
  counts: Record<string, number>;
  periods: Record<string, string>;
  notes: string[];
}
