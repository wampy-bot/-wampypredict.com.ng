"""The league table and the per-team stats (spec 10.7, step 8a part 1)."""

import pandas as pd
import pytest

from fpred.research.data import team_rows
from fpred.research.tables import league_table, sort_stats, team_stats


def games(*scores) -> pd.DataFrame:
    """Matches from (home, away, home goals, away goals[, home corners, away corners])."""
    rows = []
    for n, (home, away, hg, ag, *corners) in enumerate(scores):
        hc, ac = corners if corners else (None, None)
        rows.append({"match_id": n, "competition": "E0", "season": "2025-26",
                     "match_date": f"2025-08-{n + 10:02d}", "home_team": home, "away_team": away,
                     "home_goals": float(hg), "away_goals": float(ag),
                     "home_corners": hc, "away_corners": ac,
                     "home_yellows": 2.0, "away_yellows": 1.0, "home_reds": 0.0,
                     "away_reds": 1.0 if n == 0 else 0.0, "home_fouls": 10.0,
                     "away_fouls": 12.0, "referee": None})
    frame = pd.DataFrame(rows)
    for column in ("home_corners", "away_corners"):
        frame[column] = frame[column].astype(float)
    return team_rows(frame)


ROWS = games(("A", "B", 2, 0, 6, 3), ("B", "C", 1, 1, 4, 4), ("C", "A", 0, 3, 5, 2),
             ("A", "B", 1, 2, 7, 5))


def test_the_table_counts_points_goals_and_the_last_five_newest_first() -> None:
    table = league_table(ROWS)
    assert [r.team for r in table] == ["A", "B", "C"]
    top = table[0]
    assert (top.position, top.played, top.won, top.drawn, top.lost) == (1, 3, 2, 0, 1)
    assert (top.gf, top.ga, top.gd, top.points) == (6, 2, 4, 6)
    assert top.form == ("L", "W", "W")
    assert (table[1].points, table[1].gd, table[2].points) == (4, -1, 1)


def test_home_and_away_tables_count_only_those_matches() -> None:
    home = {r.team: r for r in league_table(ROWS, "home")}
    assert (home["A"].played, home["A"].points, home["A"].form) == (2, 3, ("L", "W"))
    assert (home["C"].played, home["C"].points) == (1, 0)
    away = {r.team: r for r in league_table(ROWS, "away")}
    assert (away["A"].played, away["A"].points) == (1, 3)


def test_ties_go_to_goal_difference_then_goals_scored_then_name() -> None:
    table = league_table(games(("X", "Y", 1, 1), ("Z", "W", 1, 1)))
    assert [r.team for r in table] == ["W", "X", "Y", "Z"]


def test_team_stats_are_per_game_and_shares_of_games() -> None:
    a = next(s for s in team_stats(ROWS) if s.team == "A")
    assert a.games == 3 and a.goals_for == pytest.approx(2.0) and a.goals_against == pytest.approx(2 / 3)
    assert a.btts == pytest.approx(1 / 3) and a.over25 == pytest.approx(2 / 3)
    assert a.over15 == pytest.approx(1.0) and a.over35 == 0.0
    assert a.clean_sheets == pytest.approx(2 / 3) and a.failed_to_score == 0.0
    assert a.corners_for == pytest.approx(5.0) and a.corners_against == pytest.approx(13 / 3)
    assert a.yellows_for == pytest.approx(5 / 3) and a.fouls_for == pytest.approx(32 / 3)
    assert a.avg_goals == pytest.approx(8 / 3)


def test_a_window_keeps_each_teams_last_games_after_the_venue_filter() -> None:
    last_one = {s.team: s for s in team_stats(ROWS, window=1)}
    assert last_one["A"].games == 1 and last_one["A"].goals_for == 1.0      # lost 1-2 at home
    home_last = {s.team: s for s in team_stats(ROWS, "home", window=6)}
    assert home_last["A"].games == 2 and "C" in home_last
    away = {s.team: s for s in team_stats(ROWS, "away")}
    assert away["A"].games == 1 and away["A"].goals_for == 3.0


def test_missing_counts_show_as_missing_not_zero() -> None:
    rows = games(("A", "B", 1, 0))
    rows["corners_for"] = float("nan")
    rows["corners_against"] = float("nan")
    a = next(s for s in team_stats(rows) if s.team == "A")
    assert a.corners_for is None and a.corners_total is None and a.corners_over95 is None


def test_stats_sort_by_any_column_with_missing_values_last() -> None:
    stats = team_stats(ROWS)
    assert [s.team for s in sort_stats(stats, "goals_for")] == ["A", "B", "C"]
    assert [s.team for s in sort_stats(stats, "goals_for", descending=False)] == ["C", "B", "A"]
    assert [s.team for s in sort_stats(stats, "nonsense")] == ["A", "B", "C"]   # by name
