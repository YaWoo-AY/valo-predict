"""The JSON format the website reads. Version 1.1.

Rules:
- Every file has `schema_version`. A change that removes or renames a field bumps the major
  number; adding an optional field bumps the minor number. The site should refuse a major
  version it does not know.
- Probabilities are 0..1 floats. Dates are ISO-8601 UTC strings ("2026-10-18T02:00:00Z").
- Teams are referenced by `team_id` everywhere; names live in teams.json (and are repeated
  in predictions/results for convenience).
- Series scores are written "a-b" from team A's side, e.g. "2-1".

`python -m valo export --schema` writes JSON Schema files next to the data, which can be used
to generate TypeScript types (e.g. with json-schema-to-typescript).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.4"   # 1.1: MetricsFile.live; 1.2: Team.logo, Team.players; 1.3: Team.logo_light;
#                          1.4: MetricsFile.gain_vs_elo

Prob = float  # documented range 0..1; checked by validators below
Region = Literal["americas", "emea", "pacific", "china"]


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- shared -----------------------------------------------------------------------
class TeamBrief(_Base):
    team_id: int
    name: str
    tag: str | None = None
    region: Region | None = None


class Reason(_Base):
    team_id: int
    factor: str = Field(description="Plain-English reason, from the favoured team's side")
    feature: str
    log_odds: float = Field(ge=0, description="Size of the contribution; larger = matters more")


class MapOutlook(_Base):
    map: str
    p_selected: Prob = Field(ge=0, le=1, description="Chance the map is picked or is the decider")
    picked_by_a: Prob = Field(ge=0, le=1)
    picked_by_b: Prob = Field(ge=0, le=1)
    decider: Prob = Field(ge=0, le=1)
    p_a_if_a_picks: Prob = Field(ge=0, le=1)
    p_a_if_b_picks: Prob = Field(ge=0, le=1)
    p_a_if_decider: Prob = Field(ge=0, le=1)


class ScoreProb(_Base):
    score: str = Field(pattern=r"^\d-\d$")
    p: Prob = Field(ge=0, le=1)


# ---- predictions.json ---------------------------------------------------------------
class Prediction(_Base):
    match_id: int | None = Field(description="VLR match id; null for hypothetical (mock) matchups")
    date: str
    event: str | None = None
    stage: str | None = None
    best_of: Literal[1, 3, 5]
    veto_format: str
    team_a: TeamBrief
    team_b: TeamBrief
    p_a_win: Prob = Field(ge=0, le=1, description="Pre-veto probability team A wins the series")
    scores: list[ScoreProb]
    map_pool: list[str]
    maps: list[MapOutlook]
    reasons: list[Reason]
    post_veto: dict | None = Field(default=None, description="Reserved: filled once the veto is known")
    locked_at: str = Field(description="When this prediction was made; never changed afterwards")
    mock: bool = Field(default=False, description="True for hypothetical matchups used for site development")


class PredictionsFile(_Base):
    schema_version: str = SCHEMA_VERSION
    generated_at: str
    predictions: list[Prediction]


# ---- results.json ------------------------------------------------------------------
class Result(_Base):
    match_id: int
    date: str
    event: str | None
    stage: str | None
    best_of: int
    team_a: TeamBrief
    team_b: TeamBrief
    p_a_win: Prob = Field(ge=0, le=1)
    p_a_win_elo: Prob | None = Field(default=None, ge=0, le=1)
    predicted_scores: list[ScoreProb] = Field(description="Post-veto score distribution")
    score: str = Field(pattern=r"^\d-\d$", description="Actual series score from team A's side")
    winner_id: int
    favourite_won: bool
    log_loss: float
    period: Literal["valid", "test", "live"]
    source: Literal["backtest", "live"] = Field(description="backtest = walk-forward replay; live = locked in advance")


class ResultsFile(_Base):
    schema_version: str = SCHEMA_VERSION
    generated_at: str
    results: list[Result]


# ---- teams.json ----------------------------------------------------------------------
class RatingPoint(_Base):
    date: str
    rating: float


class MapStrength(_Base):
    map: str
    maps_played: float = Field(description="Recency-weighted count")
    win_rate: Prob = Field(ge=0, le=1, description="Shrunk toward the team's overall rate")


class Player(_Base):
    player_id: int
    handle: str


class PlayerStats(_Base):
    player_id: int
    handle: str
    in_roster: bool = Field(description="In the team's last known lineup")
    maps: int = Field(ge=0, description="Tier 1 maps played for this team in the stats window")
    rating: float = Field(description="Average VLR rating 2.0 per map")
    acs: float = Field(description="Average combat score")
    kills: int
    deaths: int
    assists: int
    kd: float = Field(description="Kills / deaths over the window")
    kast: float | None = Field(description="Average KAST, percent")
    adr: float | None = Field(description="Average damage per round")
    hs_pct: float | None = Field(description="Average headshot percentage")
    first_kills: int
    first_deaths: int
    agents: list[str] = Field(description="Most played agents, most played first (up to 3)")


class FormEntry(_Base):
    match_id: int
    date: str
    opponent_id: int
    won: bool
    score: str


class Team(_Base):
    team_id: int
    name: str
    tag: str | None
    region: Region | None
    rating: float
    rating_rank: int
    maps_played: int
    reliable: bool = Field(description="False while the rating is still mostly the starting guess (<40 maps)")
    last_played: str | None
    rating_history: list[RatingPoint]
    map_pool: list[MapStrength]
    roster: list[Player] = Field(description="Last known lineup")
    recent_form: list[FormEntry] = Field(description="Last 10 series, newest first")
    logo: str | None = Field(default=None, description="Logo for the dark theme (VLR's dark-mode version when there "
                                                       "is one), path relative to the site root, e.g. logos/2359-1a2b3c4d.png")
    logo_light: str | None = Field(default=None, description="Logo for the light theme (VLR's normal version)")
    players: list[PlayerStats] = Field(default_factory=list,
                                       description="Player stats for this team over the stats window, best rating first")


class TeamsFile(_Base):
    schema_version: str = SCHEMA_VERSION
    stats_since: str | None = Field(default=None, description="Start date of the player stats window")
    generated_at: str
    teams: list[Team]


# ---- metrics.json ----------------------------------------------------------------------
class Summary(_Base):
    n: int
    log_loss: float
    brier: float
    accuracy: Prob
    ece: float


class PeriodMetrics(_Base):
    period: Literal["valid", "test"]
    spent: bool
    model_series: Summary
    elo_series: Summary
    model_map: Summary
    elo_map: Summary


class MonthPoint(_Base):
    month: str
    n_series: int
    log_loss_model: float
    log_loss_elo: float
    rolling_log_loss_model: float = Field(description="Over the last 3 months")
    rolling_log_loss_elo: float


class CalibrationBucket(_Base):
    lo: float
    hi: float
    n: int
    mean_pred: float
    observed: float


class LiveMetrics(_Base):
    n: int = Field(description="Settled live predictions (locked before the match)")
    void: int = Field(description="Locks voided because the match's teams changed after locking")
    pending: int = Field(description="Locked, match not played yet")
    model: Summary | None = None
    elo: Summary | None = None
    since: str | None = Field(default=None, description="Date of the first locked prediction")


class GainInterval(_Base):
    period: Literal["valid", "test", "live"]
    n_series: int
    n_events: int
    gain: float = Field(description="Mean model minus Elo series log loss; negative = the model did better")
    paired_se: float = Field(description="Standard error treating series as independent")
    ci_low: float = Field(description="95% interval from resampling whole events")
    ci_high: float
    share_below_zero: float = Field(description="Share of bootstrap draws in which the model beats Elo")
    series_for_2se: int | None = Field(description="Series needed at this effect size to reach 2 standard errors")


class MetricsFile(_Base):
    schema_version: str = SCHEMA_VERSION
    generated_at: str
    coin_flip_log_loss: float
    periods: list[PeriodMetrics]
    monthly: list[MonthPoint]
    calibration_series: list[CalibrationBucket] = Field(description="Favourite's side, valid + test")
    record_vs_elo: dict = Field(description="Series where model and Elo disagree on the favourite")
    live: LiveMetrics | None = Field(default=None, description="Added in 1.1: the live track record")
    gain_vs_elo: list[GainInterval] = Field(default_factory=list,
                                            description="Added in 1.4: how sure the series gain over Elo is, per period")


# ---- meta.json ---------------------------------------------------------------------------
class Meta(_Base):
    schema_version: str = SCHEMA_VERSION
    generated_at: str
    model_version: str
    frozen_versions: list[str]
    data_cutoff: str | None
    counts: dict[str, int]
    periods: dict[str, str]
    notes: list[str]


FILES = {
    "predictions.json": PredictionsFile,
    "results.json": ResultsFile,
    "teams.json": TeamsFile,
    "metrics.json": MetricsFile,
    "meta.json": Meta,
}
