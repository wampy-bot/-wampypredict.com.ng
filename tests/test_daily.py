import os
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from fpred.config import get_paths
from fpred.daily import run_daily
from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.db.owner import add_pick, connect_owner, frozen, get_setting, picks
from fpred.sources.base import SourceCapabilities, SourceError
from tests.synthetic import add_stats, simulate_league

TODAY = date(2026, 6, 1)
NOW = datetime(2026, 6, 1, 7, 0, tzinfo=timezone.utc)
FIXTURES = pd.DataFrame(
    [("E0", "2026-05-31", "2026-05-31T14:00:00Z", "T01", "T02"),   # yesterday
     ("E0", "2026-06-01", "2026-06-01T06:00:00Z", "T03", "T04"),   # today, already kicked off
     ("E0", "2026-06-01", "2026-06-01T19:00:00Z", "T19", "T00"),
     ("E0", "2026-06-07", None, "T05", "T06"),                     # day 7, no kickoff time
     ("E0", "2026-06-08", "2026-06-08T14:00:00Z", "T07", "T08")],  # day 8: too far ahead
    columns=["competition", "match_date", "kickoff_utc", "home_team", "away_team"])


class FakeSource:
    capabilities = SourceCapabilities("football_data_uk", ("E0",), (), False)

    def __init__(self, league: pd.DataFrame, fixtures=FIXTURES, broken_results=False) -> None:
        self.league, self.fixtures, self.broken_results = league, fixtures, broken_results
        self.asked: list[tuple[str, int]] = []

    def fetch_matches(self, competition: str, season_start: int) -> pd.DataFrame:
        self.asked.append((competition, season_start))
        if self.broken_results:
            raise SourceError("site is down")
        label = f"{season_start}-{(season_start + 1) % 100:02d}"
        return self.league[self.league["season"] == label].reset_index(drop=True)

    def fetch_fixtures(self, competitions, max_age=None) -> pd.DataFrame:
        self.fixture_max_age = max_age
        if isinstance(self.fixtures, Exception):
            raise self.fixtures
        return self.fixtures


@pytest.fixture(scope="module")
def league() -> pd.DataFrame:
    return add_stats(simulate_league(seasons=2, start_year=2024)[0])


@pytest.fixture
def paths(tmp_path, league):
    """A database that is missing the last round of 2025-26, as if the PC had been off."""
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db)
    init_db(conn)
    last_round = league["match_date"].max()
    upsert_matches(conn, league[league["match_date"] < last_round], "football_data_uk", NOW)
    conn.close()
    return paths


def test_daily_catches_up_on_results_and_freezes_the_week(paths, league) -> None:
    source = FakeSource(league)
    summary = run_daily(paths, source, TODAY, NOW)
    assert source.asked == [("E0", 2025)]                 # the current season only
    assert summary.new_results == 10 and summary.failed == []
    assert summary.fixtures == 2                          # 1 June evening and 7 June
    assert summary.frozen_matches == 2 and summary.new_lines > 20
    assert summary.ok
    conn = connect_owner(paths.owner_db)
    matches = {(r["home"], r["away"]) for r in frozen(conn)}
    assert matches == {("T19", "T00"), ("T05", "T06")}
    assert {r["issued_on"] for r in frozen(conn)} == {"2026-06-01"}
    assert get_setting(conn, "daily_last_run") == "2026-06-01T07:00:00Z"
    conn.close()


def test_picks_from_earlier_days_leave_the_slip_even_without_fixtures(paths, league) -> None:
    conn = connect_owner(paths.owner_db)
    for day in ("2026-05-31", "2026-06-01", "2026-06-07"):
        add_pick(conn, "E0", day, None, "T01", "T02", "home", "T01 win")
    run_daily(paths, FakeSource(league, fixtures=SourceError("site is down")), TODAY, NOW)
    assert [r["match_date"] for r in picks(conn)] == ["2026-06-01", "2026-06-07"]
    conn.close()


def test_only_long_unused_visitor_slips_are_deleted(paths, league) -> None:
    folder = paths.data / "visitors"
    folder.mkdir()
    for name, days in (("old", 31), ("recent", 29)):
        (folder / f"{name}.db").touch()
        stamp = (NOW - timedelta(days=days)).timestamp()
        os.utime(folder / f"{name}.db", (stamp, stamp))
    run_daily(paths, FakeSource(league, fixtures=SourceError("site is down")), TODAY, NOW)
    assert [f.name for f in folder.iterdir()] == ["recent.db"]


def test_running_twice_on_one_day_changes_nothing(paths, league) -> None:
    run_daily(paths, FakeSource(league), TODAY, NOW)
    again = run_daily(paths, FakeSource(league), TODAY, NOW)
    assert again.new_results == 0 and again.new_lines == 0 and again.frozen_matches == 2


def table_rows(path, table: str) -> list[tuple]:
    conn = connect(path)
    try:
        return sorted(tuple(r) for r in conn.execute(f"SELECT * FROM {table}"))
    finally:
        conn.close()


def test_three_runs_a_day_leave_no_duplicate_results_or_frozen_predictions(paths, league) -> None:
    """The task runs at 08:00, 12:00 and 18:00 (UK 07:00, 11:00, 17:00 in June)."""
    first = run_daily(paths, FakeSource(league), TODAY, NOW)
    matches, predictions = table_rows(paths.db, "matches"), table_rows(paths.owner_db,
                                                                       "predictions")
    assert first.new_results == 10 and len(predictions) == first.new_lines
    for hour in (11, 17):
        later = run_daily(paths, FakeSource(league), TODAY,
                          datetime(2026, 6, 1, hour, 0, tzinfo=timezone.utc))
        assert later.new_results == 0 and later.new_lines == 0
        assert len(table_rows(paths.db, "matches")) == len(matches)
        assert table_rows(paths.owner_db, "predictions") == predictions   # not a byte changed
    conn = connect_owner(paths.owner_db)
    assert get_setting(conn, "daily_last_run") == "2026-06-01T17:00:00Z"
    assert {r["issued_utc"] for r in frozen(conn)} == {"2026-06-01T07:00:00Z"}
    conn.close()


def test_a_failed_morning_is_made_good_by_a_later_run_the_same_day(paths, league) -> None:
    offline = FakeSource(league, broken_results=True, fixtures=SourceError("no internet"))
    morning = run_daily(paths, offline, TODAY, NOW)
    assert not morning.ok and morning.frozen_matches == 0 and morning.new_results == 0
    noon = run_daily(paths, FakeSource(league), TODAY,
                     datetime(2026, 6, 1, 11, 0, tzinfo=timezone.utc))
    assert noon.ok and noon.new_results == 10 and noon.frozen_matches == 2
    conn = connect_owner(paths.owner_db)
    assert {r["issued_utc"] for r in frozen(conn)} == {"2026-06-01T11:00:00Z"}
    conn.close()


def test_every_run_asks_for_a_fresh_fixture_list(paths, league) -> None:
    source = FakeSource(league)
    run_daily(paths, source, TODAY, NOW)
    assert source.fixture_max_age == timedelta(0)     # a new round may appear between runs


def test_the_next_day_adds_a_new_issue_and_counts_settled_matches(paths, league) -> None:
    run_daily(paths, FakeSource(league), TODAY, NOW)
    played = league.iloc[[0]].assign(season="2025-26", match_date="2026-06-01", home_team="T19",
                                     away_team="T00", home_goals=2, away_goals=0)
    later = pd.concat([league, played], ignore_index=True)
    summary = run_daily(paths, FakeSource(later), date(2026, 6, 2),
                        datetime(2026, 6, 2, 7, 0, tzinfo=timezone.utc))
    assert summary.new_results == 1
    # still to play: T05 v T06 (7 June) and T07 v T08 (8 June, now inside the week)
    assert summary.settled_matches == 1 and summary.waiting_matches == 2
    conn = connect_owner(paths.owner_db)
    issues = {r["issued_on"] for r in conn.execute("SELECT issued_on FROM predictions")}
    assert issues == {"2026-06-01", "2026-06-02"}
    # T19 v T00 was played on 1 June: its 1 June issue still counts, never the later one
    assert {r["issued_on"] for r in frozen(conn) if r["home"] == "T19"} == {"2026-06-01"}
    conn.close()


def test_a_source_that_is_down_is_reported_and_the_rest_still_runs(paths, league) -> None:
    summary = run_daily(paths, FakeSource(league, broken_results=True), TODAY, NOW)
    assert summary.failed and "site is down" in summary.failed[0]
    assert summary.frozen_matches == 2 and not summary.ok
    no_fixtures = run_daily(paths, FakeSource(league, fixtures=SourceError("no internet")),
                            TODAY, NOW)
    assert no_fixtures.fixtures_error == "no internet"
    assert no_fixtures.frozen_matches == 0 and not no_fixtures.ok


def test_a_league_without_enough_history_is_skipped_with_a_reason(tmp_path, league) -> None:
    paths = get_paths(tmp_path)
    paths.ensure()
    summary = run_daily(paths, FakeSource(league.head(0)), TODAY, NOW)
    assert summary.frozen_matches == 0
    assert summary.skipped and "load-history" in summary.skipped[0]


class CupSource(FakeSource):
    """A source that also loads the European cups, as WithBackups does."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.cups_loaded = 0

    def refresh_cups(self, conn, today, now):
        from fpred.sources.european import CupReport
        self.cups_loaded += 1
        return CupReport(results=2, fixtures=1)


def test_daily_loads_the_cups_and_asks_for_their_games(paths, league) -> None:
    cup_game = pd.DataFrame([("CL", "2026-06-02", "2026-06-02T19:00:00Z", "Arsenal", "PSG")],
                            columns=FIXTURES.columns)
    source = CupSource(league, fixtures=pd.concat([FIXTURES, cup_game], ignore_index=True))
    summary = run_daily(paths, source, TODAY, NOW)
    assert source.cups_loaded == 1 and summary.new_results == 12     # 10 league + 2 cup
    assert summary.fixtures == 3                      # the cup game is in the week
    # no cup history is loaded here, so the cup game says why it has no prediction
    assert any(s.startswith("CL:") for s in summary.skipped)
    assert summary.frozen_matches == 2                # the league games are unharmed


def test_a_source_that_fails_is_kept_as_a_warning_and_the_run_still_counts(paths, league) -> None:
    from fpred.sources.backups import SourceReport
    from fpred.sources.european import CupReport
    source = CupSource(league)
    source.refresh_cups = lambda conn, today, now: CupReport(error="Please pay")
    source.refresh_backups = lambda conn, today, now: [
        SourceReport("sportapi"), SourceReport("apifootball.com", error="Please pay")]
    summary = run_daily(paths, source, TODAY, NOW)
    assert summary.ok
    owner = connect_owner(paths.owner_db)
    assert get_setting(owner, "source_warnings") == (
        "apifootball.com: Please pay; European cups: Please pay")
    run_daily(paths, CupSource(league), TODAY, NOW)            # it answers again
    assert get_setting(owner, "source_warnings") == ""


def test_the_frozen_chance_comes_from_the_prices_in_the_fixture_list(paths, league) -> None:
    source = FakeSource(league)
    source.fixture_odds = lambda codes: {("E0", "2026-06-01", "T19", "T00"): {
        "home": 8.0, "draw": 5.0, "away": 1.4, "over_2.5": 1.6, "under_2.5": 2.3}}
    run_daily(paths, source, TODAY, NOW)
    home = [r["chance"] for r in frozen(connect_owner(paths.owner_db))
            if r["key"] == "home" and r["home"] == "T19"]
    assert home == [pytest.approx(1 / 8 / (1 / 8 + 1 / 5 + 1 / 1.4), abs=0.02)]
