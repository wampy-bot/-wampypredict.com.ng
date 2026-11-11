"""Did a selection win? Settling uses the stored results, so it can be redone at any time.

``settle`` returns True or False, or None when the stored match lacks what the market needs
(no half-time score, no corner count) or the key is not one the app knows.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass, field

import pandas as pd

from fpred.markets.goals_markets import market_mask
from fpred.models.counts import STAT_SOURCE_COLUMNS, STATS, with_stat_columns
from fpred.slip import count_line

MatchKey = tuple[str, str, str, str]   # competition, match date, home, away


@dataclass(frozen=True)
class Result:
    home_goals: int
    away_goals: int
    ht_home_goals: int | None = None
    ht_away_goals: int | None = None
    totals: dict[str, int] = field(default_factory=dict)   # statistic -> match total


def _half_market(key: str, result: Result) -> bool | None:
    first = (result.ht_home_goals or 0) + (result.ht_away_goals or 0)
    second = result.home_goals + result.away_goals - first
    if key == "ht_home":
        return result.ht_home_goals > result.ht_away_goals
    if key == "ht_draw":
        return result.ht_home_goals == result.ht_away_goals
    if key == "ht_away":
        return result.ht_home_goals < result.ht_away_goals
    name, _, number = key.rpartition("_")
    try:
        line = float(number)
    except ValueError:
        return None
    rules = {
        "h1_over": first > line, "h1_under": first < line,
        "h2_over": second > line, "h2_under": second < line,
        "either_half_over": first > line or second > line,
        "no_half_over": first < line and second < line,
    }
    return rules.get(name)


def settle(key: str, result: Result) -> bool | None:
    """True if the selection ``key`` won, False if it lost, None if it can't be settled."""
    counted = count_line(key)
    if counted is not None:
        stat, direction, line = counted
        total = result.totals.get(stat)
        if total is None:
            return None
        return total > line if direction == "over" else total < line
    size = max(result.home_goals, result.away_goals, 10) + 2
    mask = market_mask(key, (size, size))
    if mask is not None:
        return bool(mask[result.home_goals, result.away_goals])
    if result.ht_home_goals is None or result.ht_away_goals is None:
        return None
    return _half_market(key, result)


def _whole(value: object) -> int | None:
    if value is None or (isinstance(value, float) and math.isnan(value)) or pd.isna(value):
        return None
    return int(value)


def results_between(conn: sqlite3.Connection, first: str, last: str) -> dict[MatchKey, Result]:
    """Every stored result with a match date from ``first`` to ``last`` (ISO dates, inclusive)."""
    columns = ", ".join(f"m.{c}" for c in STAT_SOURCE_COLUMNS)
    frame = with_stat_columns(pd.read_sql_query(
        "SELECT m.competition, m.match_date, h.name AS home_team, a.name AS away_team, "
        f"m.ht_home_goals, m.ht_away_goals, {columns} FROM matches m "
        "JOIN teams h ON h.team_id = m.home_team_id JOIN teams a ON a.team_id = m.away_team_id "
        "WHERE m.match_date >= ? AND m.match_date <= ?", conn, params=[first, last]))
    found: dict[MatchKey, Result] = {}
    for row in frame.to_dict("records"):
        totals = {}
        for stat in STATS:
            home, away = _whole(row.get(f"home_{stat}")), _whole(row.get(f"away_{stat}"))
            if home is not None and away is not None:
                totals[stat] = home + away
        found[(row["competition"], row["match_date"], row["home_team"], row["away_team"])] = Result(
            int(row["home_goals"]), int(row["away_goals"]),
            _whole(row["ht_home_goals"]), _whole(row["ht_away_goals"]), totals)
    return found
