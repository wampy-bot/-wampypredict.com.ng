"""Compare two teams and league trends (spec 10.6): stored results shown as facts."""

from datetime import date, datetime, timezone

import pytest

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.facts import compare_teams, league_teams, league_trends
from tests.synthetic import add_stats, simulate_league

TODAY = date(2026, 6, 1)


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    conn = connect(tmp_path_factory.mktemp("facts") / "football.db")
    init_db(conn)
    league = add_stats(simulate_league(seasons=2, start_year=2024)[0])
    upsert_matches(conn, league, "football_data_uk", datetime(2026, 6, 1, tzinfo=timezone.utc))
    yield conn
    conn.close()


def test_league_teams_are_the_ones_that_played_in_the_last_year(conn) -> None:
    teams = league_teams(conn, "E0", TODAY)
    assert len(teams) == 20 and teams[0] == "T00" and teams == sorted(teams)
    assert league_teams(conn, "SP1", TODAY) == []


def test_compare_shows_each_teams_recent_numbers_and_their_meetings(conn) -> None:
    result = compare_teams(conn, "E0", "T19", "T00", TODAY)
    strong, weak = result.a, result.b
    assert strong.team == "T19" and len(strong.form) == 5 and set(strong.form) <= set("WDL")
    assert strong.games == 20 and strong.scored > weak.scored and strong.conceded < weak.conceded
    assert strong.wins + strong.draws + strong.losses == strong.games
    assert strong.counts["Corners"] > weak.counts["Corners"]          # T19 makes the most
    assert set(strong.counts) == {"Corners", "Cards", "Shots", "Shots on target", "Fouls"}
    assert len(result.h2h.meetings) == 4 and "T19" in result.h2h.summary


def test_compare_is_point_in_time_and_refuses_unknown_teams(conn) -> None:
    early = compare_teams(conn, "E0", "T19", "T00", date(2024, 9, 1))
    assert early.a.games <= 4 and all(m.match_date < "2024-09-01" for m in early.h2h.meetings)
    assert compare_teams(conn, "E0", "T19", "Nobody", TODAY) is None
    assert compare_teams(conn, "E0", "T19", "T19", TODAY) is None


def test_league_trends_are_shares_of_this_seasons_matches(conn) -> None:
    (trend,) = league_trends(conn, ("E0", "SP1"), TODAY)
    assert (trend.competition, trend.season, trend.games) == ("E0", "2025-26", 380)
    assert trend.home_wins + trend.draws + trend.away_wins == pytest.approx(1.0)
    assert trend.home_wins > trend.away_wins                         # the toy league has home edge
    assert 2.0 < trend.goals < 3.5 and 0 < trend.over25 < 1 and 0 < trend.btts < 1
    assert 8 < trend.corners < 12 and 2 < trend.cards < 6
    assert league_trends(conn, ("E0",), date(2024, 1, 1)) == []      # nothing played yet
