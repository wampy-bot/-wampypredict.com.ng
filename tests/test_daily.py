from datetime import date, datetime, timezone

import pandas as pd
import pytest

from fpred.config import get_paths
from fpred.daily import run_daily
from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.db.owner import connect_owner, frozen, get_setting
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

    def fetch_fixtures(self, competitions) -> pd.DataFrame:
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


def test_running_twice_on_one_day_changes_nothing(paths, league) -> None:
    run_daily(paths, FakeSource(league), TODAY, NOW)
    again = run_daily(paths, FakeSource(league), TODAY, NOW)
    assert again.new_results == 0 and again.new_lines == 0 and again.frozen_matches == 2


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
