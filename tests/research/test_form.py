"""Hot and cold (spec 10.7, step 8b part 10): last 6 games against what the ratings expected."""

from datetime import date

import pytest

from fpred.models.goals import GoalsParams
from fpred.research.form import GOALS_GAP, POINTS_GAP, form_checks, window_start
from tests.research.test_tables import games

EVEN = GoalsParams(attack={t: 0.0 for t in "ABCD"}, defence={t: 0.0 for t in "ABCD"},
                   home=0.0, rho=0.0, as_of=date(2025, 8, 1), matches={t: 30 for t in "ABCD"})
# A wins all six, B loses all six; with equal ratings each side expected about 1.4 points a game
ROWS = games(("A", "B", 3, 0), ("C", "A", 0, 2), ("A", "D", 2, 0), ("B", "A", 0, 1),
             ("A", "C", 4, 1), ("D", "A", 0, 2), ("B", "C", 0, 1), ("D", "B", 2, 0),
             ("B", "D", 1, 3), ("C", "B", 2, 0))


def test_points_and_goals_are_compared_with_what_the_ratings_expected() -> None:
    checks = {c.team: c for c in form_checks(ROWS, EVEN)}
    a = checks["A"]
    assert a.games == 6 and a.points == 18
    assert a.expected_points == pytest.approx(6 * checks["A"].expected_points / 6)
    assert 6 < a.expected_points < 10                           # about 1.4 a game
    assert a.goals_for == 14 and a.goals_against == 1
    assert a.expected_for == pytest.approx(6.0) and a.expected_against == pytest.approx(6.0)
    assert a.points_gap >= POINTS_GAP and a.heat == "hot"
    assert checks["B"].heat == "cold" and checks["B"].points == 0
    assert checks["B"].goal_gap <= -GOALS_GAP


def test_the_window_starts_at_the_oldest_of_the_teams_last_six_games() -> None:
    assert window_start(ROWS) == date(2025, 8, 10)
    assert window_start(ROWS.iloc[0:0]) is None
    assert form_checks(ROWS.iloc[0:0], EVEN) == []
