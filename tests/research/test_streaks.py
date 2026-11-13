"""Active streaks (spec 10.7, step 8a part 3)."""

from fpred.research.streaks import STREAKS, active_streaks
from tests.research.test_tables import games

# A, oldest first: home 2-0, away 3-1, home 1-1, away 2-2, home 3-2
ROWS = games(("A", "B", 2, 0), ("C", "A", 1, 3), ("A", "D", 1, 1), ("E", "A", 2, 2),
             ("A", "F", 3, 2))


def found(streaks, team="A"):
    return {s.kind: s.length for s in streaks if s.team == team}


def test_streaks_count_back_from_the_newest_game_until_they_break() -> None:
    a = found(active_streaks(ROWS, min_length=1))
    assert a["unbeaten"] == 5 and a["scored"] == 5
    assert a["wins"] == 1 and "no_win" not in a and "losses" not in a
    assert a["btts_yes"] == 4 and a["over25"] == 2
    assert "clean_sheets" not in a and "under25" not in a


def test_only_streaks_at_least_this_long_are_kept_and_sorted_longest_first() -> None:
    streaks = active_streaks(ROWS, min_length=4)
    assert [(s.team, s.kind, s.length) for s in streaks if s.team == "A"] == [
        ("A", "unbeaten", 5), ("A", "scored", 5), ("A", "btts_yes", 4)]
    lengths = [s.length for s in streaks]
    assert lengths == sorted(lengths, reverse=True)


def test_home_and_away_streaks_count_only_those_games() -> None:
    home = found(active_streaks(ROWS, "home", min_length=1))
    assert home["unbeaten"] == 3 and home["wins"] == 1 and home["over25"] == 1
    away = found(active_streaks(ROWS, "away", min_length=1))
    assert away["btts_yes"] == 2 and away["over25"] == 2 and away["unbeaten"] == 2
    assert all(s.venue == "away" for s in active_streaks(ROWS, "away", min_length=1))


def test_every_kind_has_a_plain_label_and_other_teams_have_streaks_too() -> None:
    assert len(STREAKS) == 11
    assert STREAKS["no_win"][0] == "Without a win" and STREAKS["btts_no"][0]
    b = found(active_streaks(ROWS, min_length=1), "B")
    assert b == {"losses": 1, "no_win": 1, "failed_to_score": 1, "btts_no": 1, "under25": 1}
    assert active_streaks(ROWS.iloc[0:0], min_length=1) == []
