"""The league table and per-team stats from team rows (``fpred.research.data.team_rows``).

The table orders teams by points, then goal difference, then goals scored, then name. Some
leagues break ties on head-to-head first, and points deductions are not in the free files, so
the page says the order can differ from the official one.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields

import pandas as pd

FORM_GAMES = 5


@dataclass(frozen=True)
class TableRow:
    position: int
    team: str
    played: int
    won: int
    drawn: int
    lost: int
    gf: int
    ga: int
    points: int
    form: tuple[str, ...]      # last results, newest first

    @property
    def gd(self) -> int:
        return self.gf - self.ga


def venue_rows(rows: pd.DataFrame, venue: str) -> pd.DataFrame:
    return rows if venue not in ("home", "away") else rows[rows["venue"] == venue]


def league_table(rows: pd.DataFrame, venue: str = "all") -> list[TableRow]:
    """Every team that played in ``rows``; with ``venue`` "home" or "away" only those matches
    count (a team with none still has its line)."""
    picked = venue_rows(rows, venue)
    lines = []
    for team in sorted(set(rows["team"])):
        mine = picked[picked["team"] == team]
        results = mine["result"]
        won, drawn = int((results == "W").sum()), int((results == "D").sum())
        lines.append((team, len(mine), won, drawn, int((results == "L").sum()),
                      int(mine["gf"].sum()), int(mine["ga"].sum()), 3 * won + drawn,
                      tuple(results.iloc[::-1][:FORM_GAMES])))
    lines.sort(key=lambda line: (-line[7], -(line[5] - line[6]), -line[5], line[0]))
    return [TableRow(n, *line) for n, line in enumerate(lines, start=1)]


@dataclass(frozen=True)
class TeamStats:
    competition: str
    team: str
    games: int
    goals_for: float           # per game
    goals_against: float
    avg_goals: float           # both teams, per game
    btts: float                # shares of games
    over15: float
    over25: float
    over35: float
    clean_sheets: float
    failed_to_score: float
    corners_for: float | None  # per game; None where the files recorded none
    corners_against: float | None
    corners_total: float | None
    corners_over95: float | None
    yellows_for: float | None
    reds_for: float | None
    fouls_for: float | None
    cards_total: float | None  # yellows and reds of both teams, per game


SORTABLE = frozenset(f.name for f in fields(TeamStats)) - {"competition", "team"}


def _mean(values: pd.Series) -> float | None:
    values = values.dropna()
    return float(values.mean()) if len(values) else None


def team_stats(rows: pd.DataFrame, venue: str = "all",
               window: int | None = None) -> list[TeamStats]:
    """One line per team: with ``window``, only each team's last ``window`` matches after the
    venue filter. Teams with no match left out."""
    out = []
    for (competition, team), mine in venue_rows(rows, venue).groupby(
            ["competition", "team"], sort=True):
        if window:
            mine = mine.tail(window)
        gf, ga = mine["gf"], mine["ga"]
        total = gf + ga
        corners = (mine["corners_for"] + mine["corners_against"]).dropna()
        cards = (mine["yellows_for"] + mine["reds_for"] + mine["yellows_against"]
                 + mine["reds_against"])
        out.append(TeamStats(
            competition, team, len(mine), float(gf.mean()), float(ga.mean()),
            float(total.mean()), float(((gf > 0) & (ga > 0)).mean()),
            float((total > 1.5).mean()), float((total > 2.5).mean()),
            float((total > 3.5).mean()), float((ga == 0).mean()), float((gf == 0).mean()),
            _mean(mine["corners_for"]), _mean(mine["corners_against"]),
            float(corners.mean()) if len(corners) else None,
            float((corners > 9.5).mean()) if len(corners) else None,
            _mean(mine["yellows_for"]), _mean(mine["reds_for"]), _mean(mine["fouls_for"]),
            _mean(cards)))
    return out


def sort_stats(stats: Iterable[TeamStats], key: str,
               descending: bool = True) -> list[TeamStats]:
    """By ``key`` (missing values last, ties by name); an unknown key sorts by name."""
    by_name = sorted(stats, key=lambda s: (s.team, s.competition))
    if key not in SORTABLE:
        return by_name
    present = [s for s in by_name if getattr(s, key) is not None]
    missing = [s for s in by_name if getattr(s, key) is None]
    present.sort(key=lambda s: getattr(s, key), reverse=descending)
    return present + missing
