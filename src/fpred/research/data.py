"""Stored results loaded for the league pages, one row per team per match.

Only matches already played and stored count, and only those before ``today`` (the same
point-in-time rule as the model: a game being previewed never counts in its own form). About
three seasons are loaded: enough for the referee tables, and more than the league pages need.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import date, timedelta

import numpy as np
import pandas as pd

HISTORY_DAYS = 1100
STATS: tuple[str, ...] = ("shots", "sot", "fouls", "corners", "yellows", "reds")
VENUES: dict[str, str] = {"all": "All", "home": "Home", "away": "Away"}
WINDOWS: dict[str, int | None] = {"last6": 6, "last10": 10, "season": None}
WINDOW_NAMES: dict[str, str] = {"last6": "Last 6", "last10": "Last 10", "season": "Season"}


def load_matches(conn: sqlite3.Connection, competitions: Sequence[str],
                 today: date) -> pd.DataFrame:
    """Played matches of these leagues from about three seasons back to before ``today``, oldest
    first. Counts are floats, with NaN where the file did not record them."""
    competitions = list(competitions)
    if not competitions:
        return pd.DataFrame()
    counts = ", ".join(f"m.home_{s}, m.away_{s}" for s in STATS)
    marks = ", ".join("?" for _ in competitions)
    frame = pd.read_sql_query(
        "SELECT m.match_id, m.competition, m.season, m.match_date, h.name AS home_team, "
        f"a.name AS away_team, m.home_goals, m.away_goals, {counts}, m.referee "
        "FROM matches m JOIN teams h ON h.team_id = m.home_team_id "
        "JOIN teams a ON a.team_id = m.away_team_id "
        f"WHERE m.competition IN ({marks}) AND m.match_date >= ? AND m.match_date < ? "
        "AND m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL "
        "ORDER BY m.match_date, m.match_id", conn,
        params=[*competitions, (today - timedelta(days=HISTORY_DAYS)).isoformat(),
                today.isoformat()])
    for column in frame.columns:
        if column.startswith(("home_", "away_")) and column not in ("home_team", "away_team"):
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(float)
    frame["referee"] = frame["referee"].where(frame["referee"].notna(), None)
    return frame


def _column(matches: pd.DataFrame, name: str) -> pd.Series:
    if name in matches:
        return pd.to_numeric(matches[name], errors="coerce").astype(float)
    return pd.Series(np.nan, index=matches.index, dtype=float)


def team_rows(matches: pd.DataFrame) -> pd.DataFrame:
    """Two rows per match, one from each team's side: team, opponent, venue ("home" or
    "away"), goals for and against (gf, ga), result (W, D or L), and each count as
    ``<count>_for`` and ``<count>_against``. Oldest first."""
    sides = []
    for venue, own, other in (("home", "home", "away"), ("away", "away", "home")):
        part = pd.DataFrame({
            "match_id": matches["match_id"], "competition": matches["competition"],
            "season": matches["season"], "match_date": matches["match_date"],
            "team": matches[f"{own}_team"], "opponent": matches[f"{other}_team"],
            "venue": venue, "gf": _column(matches, f"{own}_goals"),
            "ga": _column(matches, f"{other}_goals"),
            "referee": matches["referee"] if "referee" in matches else None})
        for stat in STATS:
            part[f"{stat}_for"] = _column(matches, f"{own}_{stat}")
            part[f"{stat}_against"] = _column(matches, f"{other}_{stat}")
        sides.append(part)
    rows = pd.concat(sides, ignore_index=True)
    rows["result"] = np.select([rows["gf"] > rows["ga"], rows["gf"] == rows["ga"]], ["W", "D"],
                               "L")
    return rows.sort_values(["match_date", "match_id", "venue"], kind="stable",
                            ignore_index=True)
