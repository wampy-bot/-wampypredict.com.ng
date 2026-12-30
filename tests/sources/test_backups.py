import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from fpred.db.connection import connect, init_db
from fpred.db.teams import resolve_team
from fpred.sources.backups import (
    SOURCES, WithBackups, add_missing, learn_aliases, parse_apifootball, parse_fdorg,
    parse_openligadb, parse_sportapi, refresh, stored_backups, translate,
)
from fpred.sources.base import OddsSource, SourceCapabilities, SourceError
from fpred.sources.football_data_uk import FootballDataUK
from fpred.sources.raw_store import RawStore

NOW = datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 1)

SPORTAPI = {"success": True, "data": [
    {"league_name": "League One", "league_zone": "England", "status": "FT",
     "kickoff_utc": "2026-11-29T15:00:00Z", "home_team": "Barnsley FC",
     "away_team": "Wycombe Wanderers", "home_score": 2, "away_score": 1},
    {"league_name": "League One", "league_zone": "England", "status": "Scheduled",
     "kickoff_utc": "2026-12-02T19:45:00Z", "home_team": "Wycombe Wanderers",
     "away_team": "Barnsley FC", "home_score": None, "away_score": None},
    {"league_name": "League One", "league_zone": "England", "status": "Postponed",
     "kickoff_utc": "2026-12-03T19:45:00Z", "home_team": "Barnsley FC",
     "away_team": "Wycombe Wanderers", "home_score": None, "away_score": None},
    {"league_name": "Women's FA Cup", "league_zone": "England", "status": "Scheduled",
     "kickoff_utc": "2026-12-02T19:45:00Z", "home_team": "A", "away_team": "B"},
]}


def db(tmp_path):
    conn = connect(tmp_path / "f.db")
    init_db(conn)
    return conn


def add_result(conn, code, day, home, away, hg, ag):
    h = resolve_team(conn, "football-data.co.uk", home, create=True)
    a = resolve_team(conn, "football-data.co.uk", away, create=True)
    conn.execute(
        "INSERT INTO matches (competition, season, match_date, home_team_id, away_team_id, "
        "home_goals, away_goals, source, loaded_at_utc) VALUES (?, '2026-27', ?, ?, ?, ?, ?, "
        "'football-data.co.uk', 'x')", (code, day, h, a, hg, ag))
    conn.commit()


def test_sportapi_keeps_known_leagues_finished_and_scheduled_games() -> None:
    df = parse_sportapi(json.dumps(SPORTAPI).encode())
    assert len(df) == 2
    first, second = df.to_dict("records")
    assert (first["competition"], first["match_date"], first["home_goals"]) == ("E2", "2026-11-29", 2)
    assert second["kickoff_utc"] == "2026-12-02T19:45:00Z" and pd.isna(second["home_goals"])


def test_fdorg_reads_finished_and_timed_games() -> None:
    payload = {"matches": [
        {"competition": {"code": "ELC"}, "utcDate": "2026-12-04T20:00:00Z", "status": "TIMED",
         "homeTeam": {"name": "Sheffield United FC"}, "awayTeam": {"name": "West Ham United FC"},
         "score": {"fullTime": {"home": None, "away": None}}},
        {"competition": {"code": "ELC"}, "utcDate": "2026-11-25T19:45:00Z", "status": "FINISHED",
         "homeTeam": {"name": "Burnley FC"}, "awayTeam": {"name": "Hull City AFC"},
         "score": {"fullTime": {"home": 0, "away": 2}}},
        {"competition": {"code": "CL"}, "utcDate": "2026-12-04T20:00:00Z", "status": "TIMED",
         "homeTeam": {"name": "X"}, "awayTeam": {"name": "Y"}, "score": {}},
    ]}
    df = parse_fdorg(json.dumps(payload).encode())
    assert list(df["competition"]) == ["E1", "E1"]
    assert df.iloc[1]["away_goals"] == 2


def test_openligadb_uses_the_final_score() -> None:
    payload = [{"matchDateTimeUTC": "2026-11-29T12:30:00Z", "matchIsFinished": True,
                "team1": {"teamName": "VfL Bochum"}, "team2": {"teamName": "Hertha BSC"},
                "matchResults": [{"resultTypeID": 1, "pointsTeam1": 0, "pointsTeam2": 1},
                                 {"resultTypeID": 2, "pointsTeam1": 1, "pointsTeam2": 1}]},
               {"matchDateTimeUTC": "2026-12-05T12:00:00Z", "matchIsFinished": False,
                "team1": {"teamName": "Hertha BSC"}, "team2": {"teamName": "VfL Bochum"},
                "matchResults": []}]
    df = parse_openligadb(json.dumps(payload).encode(), "D2")
    assert df.iloc[0][["home_goals", "away_goals"]].tolist() == [1, 1]
    assert pd.isna(df.iloc[1]["home_goals"])


def test_apifootball_reads_utc_times_and_strips_stage_names() -> None:
    payload = [{"country_name": "France", "league_name": "Ligue 2", "match_date": "2026-12-05",
                "match_time": "19:00", "match_status": "", "match_hometeam_name": "Metz",
                "match_awayteam_name": "Laval", "match_hometeam_score": "",
                "match_awayteam_score": ""},
               {"country_name": "England", "league_name": "National League N / S - North",
                "match_date": "2026-12-05", "match_time": "15:00", "match_status": "",
                "match_hometeam_name": "A", "match_awayteam_name": "B"}]
    df = parse_apifootball(json.dumps(payload).encode())
    assert df.to_dict("records")[0]["kickoff_utc"] == "2026-12-05T19:00:00Z"
    assert len(df) == 1
    assert parse_apifootball(b'{"error": 404, "message": "No event found"}').empty
    with pytest.raises(SourceError):
        parse_apifootball(b'{"error": 401, "message": "Invalid API key"}')


def test_apifootball_asking_for_payment_is_an_error_not_a_week_without_games() -> None:
    # it sends this with the same code 404 as "No event found"
    with pytest.raises(SourceError, match="make the payment"):
        parse_apifootball(b'{"error":404,"message":"Please make the payment for your account!"}')


def test_names_are_learned_from_a_unique_matching_result_then_used(tmp_path) -> None:
    conn = db(tmp_path)
    add_result(conn, "E2", "2026-11-29", "Barnsley", "Wycombe", 2, 1)
    rows = parse_sportapi(json.dumps(SPORTAPI).encode())
    assert learn_aliases(conn, "sportapi", rows) == 2
    upcoming = translate(conn, "sportapi", rows, TODAY, date(2026, 12, 8))
    assert translate(conn, "sportapi", rows, date(2026, 12, 3), date(2026, 12, 8)).empty
    assert upcoming[["home_team", "away_team"]].values.tolist() == [["Wycombe", "Barnsley"]]


def test_no_name_is_learned_when_two_results_fit(tmp_path) -> None:
    conn = db(tmp_path)
    add_result(conn, "E2", "2026-11-29", "Barnsley", "Wycombe", 2, 1)
    add_result(conn, "E2", "2026-11-29", "Reading", "Bolton", 2, 1)
    rows = parse_sportapi(json.dumps(SPORTAPI).encode())
    assert learn_aliases(conn, "sportapi", rows) == 0
    assert translate(conn, "sportapi", rows, TODAY, date(2026, 12, 8)).empty


def test_add_missing_keeps_the_main_source_and_skips_near_duplicates() -> None:
    cols = ["competition", "match_date", "kickoff_utc", "home_team", "away_team"]
    base = pd.DataFrame([["E2", "2026-12-02", "2026-12-02T19:45:00Z", "Wycombe", "Barnsley"]],
                        columns=cols)
    extra = pd.DataFrame([["E2", "2026-12-03", "x", "Wycombe", "Barnsley"],
                          ["E2", "2026-12-02", "y", "Reading", "Bolton"]], columns=cols)
    out = add_missing(base, extra)
    assert out["home_team"].tolist() == ["Wycombe", "Reading"]
    assert out.iloc[0]["kickoff_utc"] == "2026-12-02T19:45:00Z"


class Primary:
    capabilities = SourceCapabilities("football-data.co.uk", ("E2",), (), False)

    def __init__(self, fail=False):
        self.fail = fail

    def fetch_fixtures(self, competition, **kwargs):
        if self.fail:
            raise SourceError("down")
        return pd.DataFrame(columns=["competition", "match_date", "kickoff_utc", "home_team",
                                     "away_team"])

    def fixture_odds(self, competition):
        return {"odds": 1}


def test_refresh_stores_games_skips_sources_without_keys_and_survives_failures(tmp_path) -> None:
    conn = db(tmp_path)
    add_result(conn, "E2", "2026-11-29", "Barnsley", "Wycombe", 2, 1)
    raw = RawStore(tmp_path / "raw")
    asked = []

    def get(url, headers):
        asked.append(url)
        if "sportapi" in url:
            return json.dumps(SPORTAPI).encode() if url.endswith("2026-11-29") else b'{"data": []}'
        raise SourceError("no answer")

    env = {"SPORTAPI_KEY": "k", "FOOTBALL_DATA_ORG_KEY": "k"}
    reports = {r.name: r for r in refresh(conn, raw, pd.DataFrame(), env, TODAY, NOW, get)}
    assert reports["sportapi"].games == 1 and reports["sportapi"].error is None
    assert reports["apifootball.com"].error == "no APIFOOTBALL_COM_KEY in .env"
    assert reports["football-data.org"].error == "no answer"
    assert not any("apifootball" in u for u in asked)
    assert stored_backups(raw)["home_team"].tolist() == ["Wycombe"]
    # the key never reaches the raw store's record of where a file came from
    meta = (tmp_path / "raw" / "backups" / "sportapi_2026-11-29.json.meta.json").read_text()
    assert "k\"" not in meta.replace('"url"', "")


def test_apifootball_key_is_kept_out_of_the_stored_address() -> None:
    backup = next(s for s in SOURCES if s.name == "apifootball.com")
    request = backup.requests("SECRET", TODAY)[0]
    assert "SECRET" in request.url and "SECRET" not in request.shown
    assert "from=2026-11-24" in request.url and "to=2026-12-08" in request.url  # 14 days at most


def test_pages_see_backup_games_and_still_get_odds_from_the_main_source(tmp_path) -> None:
    conn = db(tmp_path)
    add_result(conn, "E2", "2026-11-29", "Barnsley", "Wycombe", 2, 1)
    raw = RawStore(tmp_path / "raw")
    get = lambda url, headers: (json.dumps(SPORTAPI).encode() if url.endswith("2026-11-29")
                                else b'{"data": []}')
    refresh(conn, raw, pd.DataFrame(), {"SPORTAPI_KEY": "k"}, TODAY, NOW, get,
            sources=[s for s in SOURCES if s.name == "sportapi"])
    source = WithBackups(Primary(), raw)
    assert source.fetch_fixtures(("E2",))["home_team"].tolist() == ["Wycombe"]
    assert source.fetch_fixtures(("E0",)).empty
    assert source.fixture_odds(("E2",)) == {"odds": 1}
    assert WithBackups(Primary(fail=True), raw).fetch_fixtures("E2")["away_team"].tolist() == [
        "Barnsley"]
    with pytest.raises(SourceError):
        WithBackups(Primary(fail=True), RawStore(tmp_path / "empty")).fetch_fixtures("E2")


def test_the_daily_job_still_sees_an_odds_source(tmp_path) -> None:
    raw = RawStore(tmp_path)
    assert isinstance(WithBackups(FootballDataUK(raw), raw), OddsSource)
