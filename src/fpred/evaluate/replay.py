"""Walk-forward replay: predict past matches using only what was known before each one.

The model is refit once a week, on the Monday on or before each match, using matches strictly
before that Monday. A midweek match is therefore predicted from data up to the previous Sunday.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import date

import pandas as pd

from fpred.markets.goals_markets import goal_markets, half_markets
from fpred.models.goals import (
    PRIOR_STRENGTH,
    first_half_share,
    fit_goals,
    score_grid,
    training_matches,
)

log = logging.getLogger(__name__)

BASE_COLUMNS = [
    "match_id", "season", "match_date", "home_team", "away_team",
    "home_goals", "away_goals", "ht_home_goals", "ht_away_goals",
]


def _season_matches(conn: sqlite3.Connection, competition: str, seasons: list[str]) -> pd.DataFrame:
    placeholders = ", ".join("?" * len(seasons))
    return pd.read_sql_query(
        "SELECT m.match_id, m.season, m.match_date, h.name AS home_team, a.name AS away_team, "
        "m.home_goals, m.away_goals, m.ht_home_goals, m.ht_away_goals "
        "FROM matches m JOIN teams h ON h.team_id = m.home_team_id "
        "JOIN teams a ON a.team_id = m.away_team_id "
        f"WHERE m.competition = ? AND m.season IN ({placeholders}) "
        "ORDER BY m.match_date, m.match_id",
        conn, params=[competition, *seasons],
    )


MIN_TRAINING_MATCHES = 150  # about 15 rounds; fewer and the fit is mostly guesswork


def replay(conn: sqlite3.Connection, competition: str, seasons: list[str],
           xi: float = 0.0019, window_days: int = 1095,
           min_training: int = MIN_TRAINING_MATCHES,
           prior_strength: float = PRIOR_STRENGTH) -> pd.DataFrame:
    """One row per stored match in ``seasons``: the result plus every predicted market.

    Weeks with fewer than ``min_training`` earlier matches are skipped (and logged).
    """
    if not seasons:
        return pd.DataFrame(columns=BASE_COLUMNS)
    matches = _season_matches(conn, competition, seasons)
    if matches.empty:
        return pd.DataFrame(columns=BASE_COLUMNS)
    dates = pd.to_datetime(matches["match_date"])
    mondays = (dates - pd.to_timedelta(dates.dt.day_of_week, unit="D")).dt.date

    rows = []
    for monday in sorted(set(mondays)):
        week = matches[mondays == monday]
        training = training_matches(conn, competition, monday, window_days)
        if len(training) < min_training:
            log.warning("only %d matches before %s (need %d); %d matches not predicted",
                        len(training), monday, min_training, len(week))
            continue
        params = fit_goals(training, monday, xi, prior_strength)
        share = first_half_share(conn, competition, monday, window_days)
        for match in week.to_dict("records"):
            home, away = match["home_team"], match["away_team"]
            row = {c: match[c] for c in BASE_COLUMNS}
            row["fitted_as_of"] = date.isoformat(monday)
            row["home_known"] = params.rating(home)[2]
            row["away_known"] = params.rating(away)[2]
            row.update(goal_markets(score_grid(params, home, away)))
            row.update(half_markets(params, home, away, share))
            rows.append(row)
    return pd.DataFrame(rows)
