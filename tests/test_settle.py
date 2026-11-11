from datetime import datetime, timezone

import pandas as pd
import pytest

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.settle import Result, results_between, settle
from tests.synthetic import add_stats, simulate_league

# Arsenal 2-1 Chelsea, 1-1 at half-time; 11 corners, 5 cards (4 yellows + 1 red), 24 shots,
# 9 on target (so 6 saves), 23 fouls, 1 red.
FULL = Result(home_goals=2, away_goals=1, ht_home_goals=1, ht_away_goals=1,
              totals={"corners": 11, "cards": 5, "shots": 24, "sot": 9, "saves": 6, "fouls": 23,
                      "reds": 1})
BARE = Result(home_goals=0, away_goals=0)   # no half-time score and no counts stored


@pytest.mark.parametrize("key, won", [
    ("home", True), ("draw", False), ("away", False), ("1X", True), ("X2", False), ("12", True),
    ("over_1.5", True), ("over_2.5", True), ("under_2.5", False), ("btts_yes", True),
    ("btts_no", False), ("home_over_0.5", True), ("away_over_0.5", True),
    ("home_ah_-1.5", False), ("home_ah_+1.5", True), ("away_ah_+1.5", True),
    ("away_ah_-1.5", False), ("score_2-1", True), ("score_1-1", False),
    ("ht_home", False), ("ht_draw", True), ("ht_away", False),
    ("h1_over_1.5", True), ("h1_under_1.5", False), ("h2_over_1.5", False),
    ("either_half_over_2.5", False), ("no_half_over_2.5", True),
    ("corners_over_10.5", True), ("corners_over_11.5", False), ("corners_under_11.5", True),
    ("cards_under_4.5", False), ("shots_over_23.5", True), ("sot_under_9.5", True),
    ("saves_over_6.5", False), ("fouls_over_22.5", True),
    ("reds_over_0.5", True), ("reds_under_0.5", False),
])
def test_each_market_is_settled_from_the_result(key, won) -> None:
    assert settle(key, FULL) is won


def test_three_goals_in_a_half_counts_either_half() -> None:
    late = Result(home_goals=3, away_goals=1, ht_home_goals=0, ht_away_goals=1)
    assert settle("either_half_over_2.5", late) is True       # three in the second half
    assert settle("no_half_over_2.5", late) is False


def test_a_market_without_its_data_stays_unsettled() -> None:
    assert settle("draw", BARE) is True
    for key in ("ht_draw", "h1_over_1.5", "either_half_over_2.5", "corners_over_8.5",
                "reds_over_0.5"):
        assert settle(key, BARE) is None, key
    assert settle("something_new", FULL) is None


def test_results_come_from_the_stored_matches(tmp_path) -> None:
    league = add_stats(simulate_league(seasons=1, start_year=2025)[0])
    conn = connect(tmp_path / "football.db")
    init_db(conn)
    upsert_matches(conn, league, "football_data_uk", datetime(2026, 6, 1, tzinfo=timezone.utc))
    row = league.iloc[0]
    found = results_between(conn, row["match_date"], row["match_date"])
    result = found[("E0", row["match_date"], row["home_team"], row["away_team"])]
    assert (result.home_goals, result.away_goals) == (row["home_goals"], row["away_goals"])
    assert result.ht_home_goals == row["ht_home_goals"]
    assert result.totals["corners"] == row["home_corners"] + row["away_corners"]
    assert result.totals["cards"] == (row["home_yellows"] + row["away_yellows"]
                                      + row["home_reds"] + row["away_reds"])
    assert len(found) == 10      # one round of a 20-team league
    assert results_between(conn, "2030-01-01", "2030-12-31") == {}
    assert not pd.isna(result.totals["saves"])
    conn.close()
