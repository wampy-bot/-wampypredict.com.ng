"""Hot and cold (spec 10.7, step 8b part 10): each team's last 6 league games against what our
ratings expected before those games.

The ratings used are fitted only on matches before the window starts, so the games being judged
did not shape what was expected of them. Form can be luck, and the model already counts these
games in today's ratings; the page says so.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from fpred.models.goals import GoalsParams, expected_goals, score_grid

LAST = 6
POINTS_GAP = 6.0    # points more (or fewer) than expected over the 6 games (luck alone: about 3)
GOALS_GAP = 7.0     # goal difference more (or less) than expected (luck alone: about 4)


@dataclass(frozen=True)
class FormCheck:
    competition: str
    team: str
    games: int
    points: int
    expected_points: float
    goals_for: int
    goals_against: int
    expected_for: float
    expected_against: float

    @property
    def points_gap(self) -> float:
        return self.points - self.expected_points

    @property
    def goal_gap(self) -> float:
        return (self.goals_for - self.goals_against) - (self.expected_for - self.expected_against)

    @property
    def heat(self) -> str | None:
        hot = self.points_gap >= POINTS_GAP or self.goal_gap >= GOALS_GAP
        cold = self.points_gap <= -POINTS_GAP or self.goal_gap <= -GOALS_GAP
        return "hot" if hot and not cold else "cold" if cold and not hot else None


def _last(rows: pd.DataFrame, last: int) -> pd.DataFrame:
    return rows.groupby(["competition", "team"], sort=True, group_keys=False).tail(last)


def window_start(rows: pd.DataFrame, last: int = LAST) -> date | None:
    """The oldest date among every team's last ``last`` games."""
    if rows.empty:
        return None
    return date.fromisoformat(str(_last(rows, last)["match_date"].min()))


def form_checks(rows: pd.DataFrame, params: GoalsParams, last: int = LAST) -> list[FormCheck]:
    """One line per team: its last ``last`` games, with the points and goals ``params``
    expected in each."""
    out = []
    for (competition, team), mine in _last(rows, last).groupby(["competition", "team"],
                                                               sort=True):
        points = exp_points = exp_for = exp_against = 0.0
        for g in mine.itertuples():
            home, away = (team, g.opponent) if g.venue == "home" else (g.opponent, team)
            grid = score_grid(params, home, away)
            p_home, p_draw = float(np.tril(grid, -1).sum()), float(np.trace(grid))
            p_away = 1.0 - p_home - p_draw
            lam, mu = expected_goals(params, home, away)
            if g.venue == "home":
                exp_points += 3 * p_home + p_draw
                exp_for, exp_against = exp_for + lam, exp_against + mu
            else:
                exp_points += 3 * p_away + p_draw
                exp_for, exp_against = exp_for + mu, exp_against + lam
            points += 3 if g.result == "W" else 1 if g.result == "D" else 0
        out.append(FormCheck(competition, team, len(mine), int(points), exp_points,
                             int(mine["gf"].sum()), int(mine["ga"].sum()), exp_for,
                             exp_against))
    return out
