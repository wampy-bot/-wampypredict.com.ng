"""One team's page (spec 10.7, step 8a part 5)."""

import pytest

from fpred.research.team import team_summary
from tests.research.test_streaks import ROWS


def test_a_team_summary_has_form_records_last_games_averages_and_streaks() -> None:
    a = team_summary(ROWS, "A")
    assert a.team == "A" and a.season == "2025-26" and a.position == 1
    assert a.form == ("W", "D", "D", "W", "W")                  # newest first
    assert [(g["opponent"], g["venue"], g["score"], g["result"]) for g in a.last10][:2] == [
        ("F", "home", "3-2", "W"), ("E", "away", "2-2", "D")]
    assert len(a.last10) == 5
    assert (a.home.games, a.home.won, a.home.drawn, a.home.gf, a.home.ga) == (3, 2, 1, 6, 3)
    assert (a.away.games, a.away.won, a.away.drawn, a.away.points) == (2, 1, 1, 4)
    assert a.averages.goals_for == pytest.approx(11 / 5)
    kinds = {(s.kind, s.venue): s.length for s in a.streaks}
    assert kinds[("unbeaten", "all")] == 5 and kinds[("unbeaten", "home")] == 3
    assert all(s.length >= 3 for s in a.streaks)


def test_an_unknown_team_has_no_summary() -> None:
    assert team_summary(ROWS, "Nobody") is None
