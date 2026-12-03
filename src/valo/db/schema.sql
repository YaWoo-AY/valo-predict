-- valo-predict schema (Phase 1: data foundation)
-- One SQLite file: data/valo.db. All dates are ISO-8601 strings in UTC.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS teams (
    team_id      INTEGER PRIMARY KEY,          -- VLR team id
    name         TEXT NOT NULL,
    tag          TEXT,                         -- short tag used in vetoes, e.g. PRX
    region       TEXT,                         -- americas / emea / pacific / china
    logo_url     TEXT,                         -- latest logo seen on a match page (owcdn.net)
    logo_seen    TEXT,                         -- date of the match that logo came from
    logo_night_url TEXT,                       -- VLR's dark-mode logo, from the team page
    logo_night_for TEXT                        -- the logo_url it was looked up for (a rebrand triggers a refresh)
);

-- Renames and rebrands: every known name/tag points at one canonical team_id.
CREATE TABLE IF NOT EXISTS team_aliases (
    alias        TEXT PRIMARY KEY,
    team_id      INTEGER NOT NULL REFERENCES teams(team_id)
);

CREATE TABLE IF NOT EXISTS players (
    player_id    INTEGER PRIMARY KEY,          -- VLR player id
    handle       TEXT NOT NULL,
    country      TEXT
);

CREATE TABLE IF NOT EXISTS rosters (
    team_id      INTEGER NOT NULL REFERENCES teams(team_id),
    player_id    INTEGER NOT NULL REFERENCES players(player_id),
    start_date   TEXT NOT NULL,
    end_date     TEXT,                         -- NULL = current
    role         TEXT NOT NULL DEFAULT 'player' CHECK (role IN ('player', 'stand-in', 'coach')),
    promoted_from_tier2 INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (team_id, player_id, start_date)
);

CREATE TABLE IF NOT EXISTS events (
    event_id     INTEGER PRIMARY KEY,          -- VLR event id
    name         TEXT NOT NULL,
    tier         INTEGER,                      -- 1 = partnered league / international, 2 = Challengers
    region       TEXT,                         -- NULL for international events
    lan          INTEGER,                      -- 1 / 0 / NULL unknown
    start_date   TEXT
);

CREATE TABLE IF NOT EXISTS matches (
    match_id       INTEGER PRIMARY KEY,        -- VLR match id
    event_id       INTEGER REFERENCES events(event_id),
    date           TEXT,
    team_a         INTEGER REFERENCES teams(team_id),
    team_b         INTEGER REFERENCES teams(team_id),
    best_of        INTEGER,
    stage          TEXT,
    bracket        TEXT CHECK (bracket IN ('upper', 'lower') OR bracket IS NULL),
    seed_a         INTEGER,
    seed_b         INTEGER,
    veto_format    TEXT,                       -- key into config/veto_formats (Phase 3)
    first_ban_team INTEGER REFERENCES teams(team_id),
    score_a        INTEGER,
    score_b        INTEGER,
    winner         INTEGER REFERENCES teams(team_id),
    status         TEXT NOT NULL DEFAULT 'completed' CHECK (status IN ('completed', 'upcoming', 'forfeit', 'showmatch')),
    source_url     TEXT,
    parsed_at      TEXT,
    parse_warnings TEXT,                       -- JSON list; non-empty = check this match
    header_notes   TEXT                        -- JSON list of VLR admin notes (lobby remakes, missing stats)
);

CREATE TABLE IF NOT EXISTS vetoes (
    match_id        INTEGER NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    step            INTEGER NOT NULL,          -- 1-based order
    team_id         INTEGER REFERENCES teams(team_id),   -- NULL for the decider
    action          TEXT NOT NULL CHECK (action IN ('ban', 'pick', 'side', 'decider')),
    map             TEXT,
    side_chosen     TEXT CHECK (side_chosen IN ('attack', 'defence') OR side_chosen IS NULL),
    priority_source TEXT CHECK (priority_source IN ('seed', 'coin flip', 'upper-bracket advantage') OR priority_source IS NULL),
    PRIMARY KEY (match_id, step)
);

CREATE TABLE IF NOT EXISTS maps (
    map_id          INTEGER PRIMARY KEY,       -- VLR game id
    match_id        INTEGER NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    map_name        TEXT NOT NULL,
    map_order       INTEGER NOT NULL,
    picked_by       INTEGER REFERENCES teams(team_id),   -- NULL = decider
    side_chosen_by  INTEGER REFERENCES teams(team_id),
    starting_side_a TEXT CHECK (starting_side_a IN ('attack', 'defence') OR starting_side_a IS NULL),
    score_a         INTEGER,
    score_b         INTEGER,
    winner          INTEGER REFERENCES teams(team_id),
    stats_complete  INTEGER NOT NULL DEFAULT 1 -- 0 = missing player lines or rounds: skip for stat features
);

CREATE TABLE IF NOT EXISTS rounds (
    map_id        INTEGER NOT NULL REFERENCES maps(map_id) ON DELETE CASCADE,
    round_no      INTEGER NOT NULL,
    winner        INTEGER REFERENCES teams(team_id),
    winning_side  TEXT CHECK (winning_side IN ('attack', 'defence') OR winning_side IS NULL),
    win_type      TEXT CHECK (win_type IN ('elim', 'spike', 'defuse', 'time') OR win_type IS NULL),
    economy_a     TEXT,                        -- filled from the economy tab in a later pass
    economy_b     TEXT,
    PRIMARY KEY (map_id, round_no)
);

CREATE TABLE IF NOT EXISTS player_map_stats (
    map_id        INTEGER NOT NULL REFERENCES maps(map_id) ON DELETE CASCADE,
    player_id     INTEGER NOT NULL REFERENCES players(player_id),
    team_id       INTEGER REFERENCES teams(team_id),
    agent         TEXT,
    rating        REAL,
    acs           REAL,
    kills         INTEGER,
    deaths        INTEGER,
    assists       INTEGER,
    kast          REAL,                        -- percent, 0-100
    adr           REAL,
    hs_pct        REAL,
    first_kills   INTEGER,
    first_deaths  INTEGER,
    PRIMARY KEY (map_id, player_id)
);

CREATE TABLE IF NOT EXISTS patches (
    patch         TEXT PRIMARY KEY,            -- e.g. '9.04'
    release_date  TEXT NOT NULL,
    major         INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS map_pool (
    event_id          INTEGER NOT NULL REFERENCES events(event_id),
    patch             TEXT,
    map_name          TEXT NOT NULL,
    active            INTEGER NOT NULL DEFAULT 1,
    first_active_date TEXT,
    is_returning      INTEGER NOT NULL DEFAULT 0,   -- map rotated back into the pool
    PRIMARY KEY (event_id, map_name)
);

CREATE INDEX IF NOT EXISTS idx_matches_date  ON matches(date);
CREATE INDEX IF NOT EXISTS idx_matches_event ON matches(event_id);
CREATE INDEX IF NOT EXISTS idx_maps_match    ON maps(match_id);
CREATE INDEX IF NOT EXISTS idx_pms_player    ON player_map_stats(player_id);
-- "every match of team X" (written `X IN (team_a, team_b)`) and status filters
CREATE INDEX IF NOT EXISTS idx_matches_team_a ON matches(team_a);
CREATE INDEX IF NOT EXISTS idx_matches_team_b ON matches(team_b);
CREATE INDEX IF NOT EXISTS idx_matches_status ON matches(status, date);
CREATE INDEX IF NOT EXISTS idx_pms_team      ON player_map_stats(team_id);

-- ---- Phase 2: backtest output (rebuilt on every run; bt_runs keeps the history) ----
CREATE TABLE IF NOT EXISTS bt_runs (
    run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    model       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    params      TEXT NOT NULL,                 -- JSON
    metrics     TEXT NOT NULL                  -- JSON: per split, map / series_pre / series_post
);

CREATE TABLE IF NOT EXISTS bt_map_predictions (
    model      TEXT NOT NULL,
    run_id     INTEGER NOT NULL,
    map_id     INTEGER NOT NULL,
    match_id   INTEGER NOT NULL,
    date       TEXT NOT NULL,
    team_a     INTEGER NOT NULL,
    team_b     INTEGER NOT NULL,
    map_name   TEXT NOT NULL,
    picked_by  INTEGER,
    p_a        REAL NOT NULL,                  -- predicted before the map was played
    a_won      INTEGER NOT NULL,
    split      TEXT NOT NULL,
    PRIMARY KEY (model, map_id)
);

CREATE TABLE IF NOT EXISTS bt_series_predictions (
    model      TEXT NOT NULL,
    run_id     INTEGER NOT NULL,
    match_id   INTEGER NOT NULL,
    date       TEXT NOT NULL,
    team_a     INTEGER NOT NULL,
    team_b     INTEGER NOT NULL,
    best_of    INTEGER NOT NULL,
    p_pre      REAL NOT NULL,                  -- before the veto
    p_post     REAL NOT NULL,                  -- after the veto
    score_dist TEXT NOT NULL,                  -- JSON, post-veto, e.g. {"2-0": 0.31, ...}
    a_won      INTEGER NOT NULL,
    split      TEXT NOT NULL,
    PRIMARY KEY (model, match_id)
);

CREATE TABLE IF NOT EXISTS team_ratings (
    model           TEXT NOT NULL,
    team_id         INTEGER NOT NULL,
    rating          REAL NOT NULL,
    region_strength REAL NOT NULL,
    maps_played     INTEGER NOT NULL,
    PRIMARY KEY (model, team_id)
);

CREATE TABLE IF NOT EXISTS team_map_ratings (
    model       TEXT NOT NULL,
    team_id     INTEGER NOT NULL,
    map_name    TEXT NOT NULL,
    map_offset  REAL NOT NULL,
    games       INTEGER NOT NULL,
    PRIMARY KEY (model, team_id, map_name)
);

-- ---- Phase 4: tier 2 ----------------------------------------------------------------
-- Tier 2 (Challengers etc.) matches are stored with events.tier = 2 and used ONLY to seed
-- newcomers. Everything that should see the partnered leagues alone reads this view.
CREATE VIEW IF NOT EXISTS tier1_matches AS
    SELECT m.* FROM matches m LEFT JOIN events e ON e.event_id = m.event_id
    WHERE e.tier IS NULL OR e.tier = 1;

-- ---- Phase 6: live predictions -----------------------------------------------------------
-- One row per match, written before the match starts and never changed afterwards. The
-- triggers make the table append-only at the database level: an UPDATE or DELETE aborts.
CREATE TABLE IF NOT EXISTS live_predictions (
    match_id      INTEGER PRIMARY KEY,
    locked_at     TEXT NOT NULL,
    model_version TEXT NOT NULL,
    match_date    TEXT,
    team_a        INTEGER NOT NULL,
    team_b        INTEGER NOT NULL,
    best_of       INTEGER NOT NULL,
    p_a_win       REAL NOT NULL,             -- model, pre-veto
    p_a_win_elo   REAL NOT NULL,             -- Elo baseline at the same moment
    prediction    TEXT NOT NULL              -- the full prediction exactly as published (JSON)
);

CREATE TRIGGER IF NOT EXISTS live_predictions_no_update BEFORE UPDATE ON live_predictions
BEGIN SELECT RAISE(ABORT, 'live_predictions is append-only: locked predictions cannot change'); END;

CREATE TRIGGER IF NOT EXISTS live_predictions_no_delete BEFORE DELETE ON live_predictions
BEGIN SELECT RAISE(ABORT, 'live_predictions is append-only: locked predictions cannot be deleted'); END;
