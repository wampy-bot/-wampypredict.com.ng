"""Referee numbers from the English files (spec 10.7, step 8a part 4)."""

import pandas as pd
import pytest

from fpred.research.referees import referee_table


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
])


def test_each_referee_gets_games_cards_fouls_and_home_wins_per_game() -> None:
    table = {r.name: r for r in referee_table(MATCHES)}
    assert set(table) == {"M Smith", "K Jones"}               # England only, named referees
    smith = table["M Smith"]
    assert smith.games == 3 and smith.competitions == ("E0", "E1")
    assert smith.yellows == pytest.approx((3 + 6 + 3) / 3)
    assert smith.reds == pytest.approx(1 / 3) and smith.fouls == pytest.approx(22.0)
    assert smith.home_wins == pytest.approx(1 / 3)
    assert table["K Jones"].games == 2


def test_the_table_can_be_cut_to_a_league_and_seasons_and_is_busiest_first() -> None:
    assert [r.name for r in referee_table(MATCHES)] == ["M Smith", "K Jones"]
    e1 = referee_table(MATCHES, competitions=("E1",))
    assert [(r.name, r.games) for r in e1] == [("M Smith", 1)]
    this_season = {r.name: r.games for r in referee_table(MATCHES, seasons={"2025-26"})}
    assert this_season == {"M Smith": 3, "K Jones": 1}
    assert referee_table(MATCHES.iloc[0:0]) == []
