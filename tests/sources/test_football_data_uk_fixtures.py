from datetime import date, datetime, timedelta, timezone

import pytest

from fpred.leagues import LEAGUES
from fpred.sources.base import SourceError
from fpred.sources.football_data_uk import FIXTURES_URL, FootballDataUK, parse_fixtures_csv
from fpred.sources.raw_store import RawStore

COLUMNS = ["competition", "match_date", "kickoff_utc", "home_team", "away_team"]
FIXTURES = (
    "﻿Div,Date,Time,HomeTeam,AwayTeam,Referee,B365H,B365D,B365A\n"
    "E0,14/11/2026,12:30,Arsenal,Chelsea,M Oliver,1.9,3.6,4.2\n"
    "E0,15/11/2026,16:30,Man United,Nott'm Forest,,2.1,3.4,3.5\n"
    "D1,14/11/2026,14:30,Bayern Munich,Dortmund,,1.5,4.5,6.0\n"
    ",,,,,,,,\n"
)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


class FakeFetcher:
    def __init__(self, payload: bytes) -> None:
        self.payload, self.calls, self.fail = payload, [], False

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        if self.fail:
            raise SourceError(f"could not download {url}")
        return self.payload


def make(tmp_path, payload: bytes = FIXTURES.encode()):
    fetch, clock = FakeFetcher(payload), Clock()
    src = FootballDataUK(RawStore(tmp_path), fetcher=fetch,
                         today=lambda: date(2026, 11, 10), now=clock)
    return src, fetch, clock


def test_parse_keeps_only_the_asked_division() -> None:
    df = parse_fixtures_csv(FIXTURES.encode(), "E0")
    assert list(df.columns) == COLUMNS
    assert df.to_dict("records") == [
        {"competition": "E0", "match_date": "2026-11-14", "kickoff_utc": "2026-11-14T12:30:00Z",
         "home_team": "Arsenal", "away_team": "Chelsea"},
        {"competition": "E0", "match_date": "2026-11-15", "kickoff_utc": "2026-11-15T16:30:00Z",
         "home_team": "Man United", "away_team": "Nott'm Forest"},
    ]


def test_parse_can_keep_several_divisions() -> None:
    df = parse_fixtures_csv(FIXTURES.encode(), ("D1", "E0", "SP1"))
    assert list(df["competition"]) == ["E0", "E0", "D1"]
    assert df.iloc[2].home_team == "Bayern Munich"


def test_the_source_covers_all_22_leagues_of_the_site() -> None:
    assert FootballDataUK.capabilities.competitions == (
        "E0", "SP1", "I1", "D1", "F1", "N1", "P1", "E1", "B1", "T1", "G1", "SC0",
        "E2", "E3", "EC", "D2", "I2", "SP2", "F2", "SC1", "SC2", "SC3")
    assert tuple(LEAGUES) == FootballDataUK.capabilities.competitions
    assert LEAGUES["SP1"] == "Spain: La Liga"
    assert LEAGUES["EC"] == "England: National League" and LEAGUES["I2"] == "Italy: Serie B"


def test_the_lower_divisions_in_the_fixture_list_are_kept() -> None:
    text = ("Div,Date,Time,HomeTeam,AwayTeam\n"
            "E1,25/11/2026,19:45,Bolton,West Brom\n"
            "EC,25/11/2026,19:45,Yeovil,Altrincham\n"
            "I2,25/11/2026,19:30,Bari,Palermo\n")
    df = parse_fixtures_csv(text.encode(), tuple(LEAGUES))
    assert list(df["competition"]) == ["E1", "EC", "I2"]


def test_parse_with_no_matches_for_the_division_gives_an_empty_table() -> None:
    df = parse_fixtures_csv(FIXTURES.encode(), "SP1")
    assert df.empty and list(df.columns) == COLUMNS


def test_parse_rejects_something_that_is_not_a_fixtures_file() -> None:
    with pytest.raises(SourceError):
        parse_fixtures_csv(b"<html>error page</html>", "E0")


def test_fetch_stores_the_raw_file(tmp_path) -> None:
    src, fetch, _ = make(tmp_path)
    assert len(src.fetch_fixtures("E0")) == 2
    assert fetch.calls == [FIXTURES_URL]
    assert RawStore(tmp_path).read("football_data_uk", "fixtures.csv") == FIXTURES.encode()


def test_fetch_reuses_a_copy_younger_than_six_hours(tmp_path) -> None:
    src, fetch, clock = make(tmp_path)
    src.fetch_fixtures("E0")
    clock.now += timedelta(hours=5, minutes=59)
    assert len(src.fetch_fixtures("E0")) == 2
    assert len(fetch.calls) == 1


def test_fetch_downloads_again_after_six_hours(tmp_path) -> None:
    src, fetch, clock = make(tmp_path)
    src.fetch_fixtures("E0")
    clock.now += timedelta(hours=6, minutes=1)
    src.fetch_fixtures("E0")
    assert len(fetch.calls) == 2


def test_failed_refresh_falls_back_to_the_stored_copy(tmp_path) -> None:
    src, fetch, clock = make(tmp_path)
    src.fetch_fixtures("E0")
    clock.now += timedelta(hours=7)
    fetch.fail = True
    assert len(src.fetch_fixtures("E0")) == 2


def test_failed_download_with_nothing_stored_raises(tmp_path) -> None:
    src, fetch, _ = make(tmp_path)
    fetch.fail = True
    with pytest.raises(SourceError):
        src.fetch_fixtures("E0")


def test_unreadable_download_is_not_stored(tmp_path) -> None:
    src, _, _ = make(tmp_path, b"<html>error page</html>")
    with pytest.raises(SourceError):
        src.fetch_fixtures("E0")
    assert not RawStore(tmp_path).has("football_data_uk", "fixtures.csv")


# --- bookmaker odds listed with the fixtures (Quick slip's "best value") --------------------

def test_fixture_odds_use_the_average_price_and_fall_back_to_one_bookmaker() -> None:
    from fpred.sources.football_data_uk import parse_fixture_odds
    text = ("Div,Date,Time,HomeTeam,AwayTeam,B365H,B365D,B365A,AvgH,AvgD,AvgA,Avg>2.5,Avg<2.5\n"
            "E0,14/11/2026,12:30,Arsenal,Chelsea,1.9,3.6,4.2,1.95,3.5,4.0,1.8,2.0\n"
            "E0,15/11/2026,16:30,Leeds,Hull,2.1,3.4,3.5,,,,,\n"
            "E0,15/11/2026,16:30,Stoke,Derby,,,,,,,abc,1.0\n"
            "D1,14/11/2026,14:30,Bayern Munich,Dortmund,1.5,4.5,6.0,1.5,4.4,6.2,1.5,2.5\n")
    odds = parse_fixture_odds(text.encode(), "E0")
    assert odds == {
        ("E0", "2026-11-14", "Arsenal", "Chelsea"): {
            "home": 1.95, "draw": 3.5, "away": 4.0, "over_2.5": 1.8, "under_2.5": 2.0},
        ("E0", "2026-11-15", "Leeds", "Hull"): {"home": 2.1, "draw": 3.4, "away": 3.5},
    }
    assert parse_fixture_odds(FIXTURES.encode(), ("E0", "D1"))[
        ("D1", "2026-11-14", "Bayern Munich", "Dortmund")] == {"home": 1.5, "draw": 4.5, "away": 6.0}


def test_stored_fixture_odds_are_read_without_another_download(tmp_path) -> None:
    src, fetch, _ = make(tmp_path)
    assert src.fixture_odds("E0") == {}            # nothing stored yet: no odds, no download
    src.fetch_fixtures("E0")
    assert src.fixture_odds("E0")[("E0", "2026-11-14", "Arsenal", "Chelsea")]["home"] == 1.9
    assert len(fetch.calls) == 1


def test_fixture_referees_are_read_where_the_file_names_one(tmp_path) -> None:
    from fpred.sources.football_data_uk import parse_fixture_referees
    assert parse_fixture_referees(FIXTURES.encode(), ("E0", "D1")) == {
        ("E0", "2026-11-14", "Arsenal", "Chelsea"): "M Oliver"}
    src, fetch, _ = make(tmp_path)
    assert src.fixture_referees("E0") == {}                     # nothing stored yet
    src.fetch_fixtures("E0")
    assert src.fixture_referees("E0") == {("E0", "2026-11-14", "Arsenal", "Chelsea"): "M Oliver"}
    assert len(fetch.calls) == 1


def test_fixtures_can_be_asked_for_fresh_even_when_the_stored_copy_is_new(tmp_path) -> None:
    src, fetch, clock = make(tmp_path)
    src.fetch_fixtures("E0")
    clock.now += timedelta(hours=4)
    src.fetch_fixtures("E0")
    assert len(fetch.calls) == 1                          # the pages reuse a copy under 6 hours
    src.fetch_fixtures("E0", max_age=timedelta(0))
    assert len(fetch.calls) == 2                          # the daily job always asks again
    fetch.fail = True
    stored = src.fetch_fixtures("E0", max_age=timedelta(0))
    assert len(stored) == 2                               # offline: the stored copy is used
