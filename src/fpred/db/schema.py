"""Database tables. Every statement is safe to run again on an existing database."""

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS teams (
  team_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS team_aliases (
  source TEXT NOT NULL, alias TEXT NOT NULL,
  team_id INTEGER NOT NULL REFERENCES teams(team_id),
  PRIMARY KEY (source, alias));
CREATE TABLE IF NOT EXISTS unmatched_names (
  source TEXT NOT NULL, name TEXT NOT NULL, first_seen_utc TEXT NOT NULL,
  PRIMARY KEY (source, name));
CREATE TABLE IF NOT EXISTS matches (
  match_id INTEGER PRIMARY KEY,
  competition TEXT NOT NULL, season TEXT NOT NULL,
  match_date TEXT NOT NULL, kickoff_utc TEXT,
  home_team_id INTEGER NOT NULL REFERENCES teams(team_id),
  away_team_id INTEGER NOT NULL REFERENCES teams(team_id),
  home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL,
  ht_home_goals INTEGER, ht_away_goals INTEGER,
  home_shots INTEGER, away_shots INTEGER, home_sot INTEGER, away_sot INTEGER,
  home_fouls INTEGER, away_fouls INTEGER, home_corners INTEGER, away_corners INTEGER,
  home_yellows INTEGER, away_yellows INTEGER, home_reds INTEGER, away_reds INTEGER,
  referee TEXT, home_xg REAL, away_xg REAL,
  source TEXT NOT NULL, loaded_at_utc TEXT NOT NULL,
  UNIQUE (competition, season, match_date, home_team_id, away_team_id));
CREATE TABLE IF NOT EXISTS odds (
  match_id INTEGER NOT NULL REFERENCES matches(match_id),
  bookmaker TEXT NOT NULL, market TEXT NOT NULL, selection TEXT NOT NULL,
  is_closing INTEGER NOT NULL, price REAL NOT NULL,
  PRIMARY KEY (match_id, bookmaker, market, selection, is_closing));
"""
