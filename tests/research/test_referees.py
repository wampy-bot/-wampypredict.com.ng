"""Referee numbers from the English and Scottish files (spec 10.7, step 8a part 4)."""

import pandas as pd
import pytest

from fpred.research.referees import REFEREE_LEAGUES, referee_table


def match(n, referee, hg, ag, competition="E0", season="2025-26", yellows=(1, 2), reds=(0, 0),
          fouls=(10, 12)):
    return {"match_id": n, "competition": competition, "season": season,
            "match_date": f"2025-09-{n + 1:02d}", "home_team": f"H{n}", "away_team": f"A{n}",
            "home_goals": float(hg), "away_goals": float(ag),
            "home_yellows": float(yellows[0]), "away_yellows": float(yellows[1]),
            "home_reds": float(reds[0]), "away_reds": float(reds[1]),
            "home_fouls": float(fouls[0]), "away_fouls": float(fouls[1]), "referee": referee}


MATCHES = pd.DataFrame([
    match(0, "M Smith", 2, 0, reds=(0, 1)), match(1, "M Smith", 1, 1, yellows=(3, 3)),
    match(2, "M Smith", 0, 1, competition="E1"),
    match(3, "K Jones", 3, 1), match(4, None, 1, 0), match(5, "K Jones", 0, 0, season="2024-25"),
    match(6, "Z Other", 1, 0, competition="SP1"),
    match(7, "M Smith", 2, 2, competition="SC0"),               # a different person, in Scotland
])


def test_each_referee_gets_games_cards_fouls_and_home_wins_per_game() -> None:
    table = {(r.country, r.name): r for r in referee_table(MATCHES)}
    assert set(table) == {("England", "M Smith"), ("England", "K Jones"),
                          ("Scotland", "M Smith")}              # named referees only
    smith = table[("England", "M Smith")]
    assert smith.games == 3 and smith.competitions == ("E0", "E1")
    assert smith.yellows == pytest.approx((3 + 6 + 3) / 3)
    assert smith.reds == pytest.approx(1 / 3) and smith.fouls == pytest.approx(22.0)
    assert smith.home_wins == pytest.approx(1 / 3)
    assert table[("England", "K Jones")].games == 2
    assert table[("Scotland", "M Smith")].games == 1           # never mixed with England's
    assert REFEREE_LEAGUES == ("E0", "E1", "SC0",                # files that name the referee
                               "E2", "E3", "EC", "SC1", "SC2", "SC3")


def test_the_table_can_be_cut_to_a_league_and_seasons_and_is_busiest_first() -> None:
    assert [r.name for r in referee_table(MATCHES)][:2] == ["M Smith", "K Jones"]
    e1 = referee_table(MATCHES, competitions=("E1",))
    assert [(r.name, r.games) for r in e1] == [("M Smith", 1)]
    this_season = {(r.country, r.name): r.games
                   for r in referee_table(MATCHES, seasons={"2025-26"})}
    assert this_season == {("England", "M Smith"): 3, ("England", "K Jones"): 1,
                           ("Scotland", "M Smith"): 1}
    assert referee_table(MATCHES.iloc[0:0]) == []
