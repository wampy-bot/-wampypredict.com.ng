import json
from datetime import date, datetime, timezone

import pytest

from fpred.db.connection import connect, init_db
from fpred.db.teams import resolve_team
from fpred.models.goals import training_matches
from fpred.sources.base import SourceError
from fpred.sources.european import (
    CUP_ALIASES, load_cups, parse_cup, stored_cup_fixtures,
)
from fpred.sources.raw_store import RawStore

NOW = datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 8)


def event(stage, home, away, status, score=("", ""), ft=("", ""), ht=("", ""),
          day="2026-12-02", time="20:00", league="UEFA Champions League"):
    return {"league_name": f"{league} - {stage}", "match_date": day, "match_time": time,
            "match_status": status, "match_hometeam_name": home, "match_awayteam_name": away,
            "match_hometeam_score": score[0], "match_awayteam_score": score[1],
            "match_hometeam_ft_score": ft[0], "match_awayteam_ft_score": ft[1],
            "match_hometeam_halftime_score": ht[0], "match_awayteam_halftime_score": ht[1]}


SAMPLE = [
    event("League Phase", "Manchester City", "Sporting Lisbon", "Finished", ("3", "1"),
          ("3", "1"), ("2", "0")),
    # went to extra time: the headline score is 3-1 but the 90 minutes ended 2-1
    event("Round of 16", "PSV", "Juventus", "After ET", ("3", "1"), ("2", "1"), ("0", "0")),
    event("Quarter-finals", "Liverpool", "PSG", "After Pen.", ("0", "2"), ("0", "1"), ("0", "1")),
    event("League Phase", "Arsenal", "Salzburg", "Not Started", day="2026-12-09"),
    event("1st Qualifying Round", "Aktobe", "Bissen", "Finished", ("1", "0"), ("1", "0")),
    event("Play-offs", "Aktobe", "Bissen", "Finished", ("1", "0"), ("1", "0")),
    event("League Phase", "Arsenal", "Salzburg", "Postponed", day="2026-12-10"),
    event("League Phase", "Real Madrid", "Dinamo Zagreb", "Finished", ("", ""), ("", "")),
]
CONTENT = json.dumps(SAMPLE).encode()
KEY = {"APIFOOTBALL_COM_KEY": "k"}


def test_parse_keeps_only_the_main_competition_and_the_90_minute_score() -> None:
    played, upcoming = parse_cup(CONTENT, "CL")
    rows = {(r["home_team"], r["away_team"]): r for r in played.to_dict("records")}
    assert set(rows) == {("Man City", "Sp Lisbon"), ("PSV", "Juventus"), ("Liverpool", "PSG")}
    psv = rows[("PSV", "Juventus")]
    assert (psv["home_goals"], psv["away_goals"]) == (2, 1)
    pens = rows[("Liverpool", "PSG")]
    assert (pens["home_goals"], pens["away_goals"]) == (0, 1)
    assert rows[("Man City", "Sp Lisbon")]["ht_home_goals"] == 2
    assert rows[("Man City", "Sp Lisbon")]["season"] == "2026-27"
    assert rows[("Man City", "Sp Lisbon")]["competition"] == "CL"
    assert [(r["home_team"], r["away_team"]) for r in upcoming.to_dict("records")] == [
        ("Arsenal", "Salzburg")]
    assert upcoming.iloc[0]["kickoff_utc"] == "2026-12-09T20:00:00Z"


def test_two_spellings_of_one_club_are_one_team_and_unrelated_clubs_stay_apart() -> None:
    assert CUP_ALIASES["Din. Zagreb"] == CUP_ALIASES["D. Zagreb"] == CUP_ALIASES["Dinamo Zagreb"]
    assert CUP_ALIASES["Sabah Baku"] == CUP_ALIASES["Sabah FC"]
    assert CUP_ALIASES["Club Brugge KV"] == "Club Brugge"
    # "Red Star" in our database is the French club, and "AEK" is the Athens one
    assert "Red Star" not in CUP_ALIASES.values() and "AEK" not in CUP_ALIASES.values()


@pytest.fixture
def conn(tmp_path):
    connection = connect(tmp_path / "f.db")
    init_db(connection)
    return connection


def fake_get(content):
    seen = []

    def get(url, headers):
        seen.append(url)
        return content
    get.seen = seen
    return get


def test_load_stores_results_under_our_own_team_names_and_is_safe_to_repeat(conn, tmp_path) -> None:
    domestic = resolve_team(conn, "football-data.co.uk", "Man City", create=True)
    conn.commit()
    raw = RawStore(tmp_path / "raw")
    get = fake_get(CONTENT)
    report = load_cups(conn, raw, KEY, TODAY, NOW, first=date(2026, 12, 1), get=get)
    assert report.error is None and report.results == 3 * 3   # 3 results in each of 3 cups
    assert "league_id=3" in get.seen[0] and "timezone=UTC" in get.seen[0]
    row = conn.execute("SELECT competition, home_team_id FROM matches WHERE home_goals = 3 "
                       "AND competition = 'CL'").fetchone()
    assert row[1] == domestic                                # Manchester City is our Man City
    before = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    load_cups(conn, raw, KEY, TODAY, NOW, first=date(2026, 12, 1), get=get)
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == before
    fixtures = stored_cup_fixtures(raw)
    assert set(fixtures["competition"]) == {"CL", "EL", "ECL"}
    assert ("Arsenal", "Salzburg") in set(zip(fixtures["home_team"], fixtures["away_team"]))


def test_a_cup_fixture_uses_the_stored_name_of_a_team_we_already_know(conn, tmp_path) -> None:
    resolve_team(conn, "football-data.co.uk", "Man City", create=True)
    conn.commit()
    raw = RawStore(tmp_path / "raw")
    content = json.dumps([event("League Phase", "Manchester City", "Salzburg", "Not Started",
                                day="2026-12-09")]).encode()
    load_cups(conn, raw, KEY, TODAY, NOW, first=date(2026, 12, 1), get=fake_get(content))
    assert set(stored_cup_fixtures(raw)["home_team"]) == {"Man City"}


def test_no_key_is_reported_not_raised(conn, tmp_path) -> None:
    report = load_cups(conn, RawStore(tmp_path / "raw"), {}, TODAY, NOW, first=TODAY)
    assert report.error and "APIFOOTBALL_COM_KEY" in report.error


def test_a_source_failure_is_reported_and_stops_nothing(conn, tmp_path) -> None:
    def broken(url, headers):
        raise SourceError("no answer")
    report = load_cups(conn, RawStore(tmp_path / "raw"), KEY, TODAY, NOW, first=TODAY, get=broken)
    assert report.error == "no answer"


def test_a_payment_request_is_reported_and_no_event_found_is_not(conn, tmp_path) -> None:
    def load(message):
        content = json.dumps({"error": 404, "message": message}).encode()
        return load_cups(conn, RawStore(tmp_path / "raw"), KEY, TODAY, NOW, first=TODAY,
                         get=fake_get(content))
    assert load("Please make the payment for your account!").error == (
        "Please make the payment for your account!")
    assert load("No event found (please check your plan)!").error is None


def test_both_cups_are_trained_together(conn, tmp_path) -> None:
    load_cups(conn, RawStore(tmp_path / "raw"), KEY, TODAY, NOW, first=date(2026, 12, 1),
              get=fake_get(CONTENT))
    for code in ("CL", "EL", "ECL"):
        assert len(training_matches(conn, code, date(2026, 12, 8))) == 3
    assert len(training_matches(conn, "E0", date(2026, 12, 8))) == 0   # other leagues unchanged
