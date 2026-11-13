"""Team ratings from the goals model (spec 10.7, step 8b part 8)."""

import math
from datetime import date

import pytest

from fpred.models.goals import GoalsParams
from fpred.research.ratings import STEADY, team_ratings


def params(attack, defence, as_of=date(2026, 6, 1)) -> GoalsParams:
    return GoalsParams(attack=attack, defence=defence, home=0.2, rho=0.0, as_of=as_of,
                       matches={t: 30 for t in attack})


NOW = params({"A": 0.3, "B": 0.0, "C": -0.3}, {"A": -0.2, "B": 0.0, "C": 0.2})
BEFORE = params({"A": 0.1, "B": 0.0, "C": -0.1}, {"A": 0.0, "B": 0.0, "C": 0.0},
                date(2026, 5, 4))


def test_ratings_are_goals_against_an_average_team_ranked_by_the_difference() -> None:
    ratings = team_ratings(NOW, None, ["A", "B", "C"])
    assert [r.team for r in ratings] == ["A", "B", "C"]
    a = ratings[0]
    assert a.attack == pytest.approx(math.exp(0.3 + 0.0 + 0.1))   # league-average defence 0
    assert a.defence == pytest.approx(math.exp(0.0 - 0.2 + 0.1))  # goals let in: lower is better
    assert a.overall == pytest.approx(a.attack - a.defence)
    assert a.change is None and a.arrow == ""


def test_the_change_over_four_weeks_gets_an_arrow_only_when_it_is_more_than_a_wobble() -> None:
    by_team = {r.team: r for r in team_ratings(NOW, BEFORE, ["A", "B", "C"])}
    assert by_team["A"].change > STEADY and by_team["A"].arrow == "up"
    assert by_team["C"].change < -STEADY and by_team["C"].arrow == "down"
    assert abs(by_team["B"].change) <= STEADY and by_team["B"].arrow == "steady"


def test_a_team_the_model_barely_knows_is_marked() -> None:
    thin = params({"A": 0.3, "B": 0.0}, {"A": -0.2, "B": 0.0})
    thin.matches["B"] = 3
    by_team = {r.team: r for r in team_ratings(thin, None, ["A", "B"])}
    assert by_team["A"].known and not by_team["B"].known
    assert team_ratings(NOW, None, []) == []
