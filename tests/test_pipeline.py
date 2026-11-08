from datetime import date, datetime, timezone

import pandas as pd

from fpred.db.connection import connect, init_db
from fpred.pipeline import last_n_seasons, load_history
from fpred.sources.base import SourceCapabilities, SourceError
from fpred.sources.football_data_uk import parse_matches_csv, parse_odds_csv
from tests.samples import NEW, NEW_ODDS, OLD

NOW = datetime(2026, 11, 7, tzinfo=timezone.utc)


class FakeSource:
    capabilities = SourceCapabilities("fake", ("E0",), (), False)

    def fetch_matches(self, competition: str, season_start: int) -> pd.DataFrame:
        if season_start == 2025:
            raise SourceError("HTTP 503 for https://example/2526/E0.csv")
        text = OLD if season_start == 2017 else NEW
        return parse_matches_csv(text.encode(), competition, season_start)


class ScriptedSource:
    """Returns the given CSV text, or raises the given exception."""

    capabilities = SourceCapabilities("fake", ("E0",), (), False)

    def __init__(self, outcome) -> None:
        self.outcome = outcome

    def fetch_matches(self, competition: str, season_start: int) -> pd.DataFrame:
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return parse_matches_csv(self.outcome.encode(), competition, season_start)


def test_unexpected_error_is_reported_and_the_run_continues(tmp_path) -> None:
    conn = connect(tmp_path / "p.db"); init_db(conn)
    out = load_history(conn, ScriptedSource(PermissionError("E0_2627.csv is open in Excel")),
                       "E0", [2026], NOW)
    assert out[0].failed is not None and "open in Excel" in out[0].failed


def test_rows_the_source_no_longer_has_are_reported(tmp_path) -> None:
    conn = connect(tmp_path / "p.db"); init_db(conn)
    first = load_history(conn, ScriptedSource(NEW), "E0", [2026], NOW)
    assert first[0].new_teams == ("Arsenal", "Chelsea", "Everton", "Fulham")
    corrected = NEW.replace("01/11/2026,15:00,Everton", "02/11/2026,15:00,Everton")
    second = load_history(conn, ScriptedSource(corrected), "E0", [2026], NOW)
    assert second[0].missing_from_source == ("E0 2026-27 2026-11-01 Everton v Fulham",)
    assert second[0].new_teams == ()


class SourceWithOdds(ScriptedSource):
    def fetch_odds(self, competition: str, season_start: int) -> pd.DataFrame:
        return parse_odds_csv(NEW_ODDS.encode(), competition, season_start)


def test_odds_are_loaded_with_the_matches(tmp_path) -> None:
    conn = connect(tmp_path / "p.db"); init_db(conn)
    out = load_history(conn, SourceWithOdds(NEW), "E0", [2026], NOW)
    assert out[0].odds == 15
    assert conn.execute("SELECT COUNT(*) FROM odds").fetchone()[0] == 15


def test_last_n_seasons() -> None:
    assert last_n_seasons(date(2026, 11, 7), 3) == [2024, 2025, 2026]


def test_one_failed_season_does_not_stop_the_rest(tmp_path) -> None:
    conn = connect(tmp_path / "p.db"); init_db(conn)
    out = load_history(conn, FakeSource(), "E0", [2017, 2025, 2026], NOW)
    assert [s.season for s in out] == ["2017-18", "2025-26", "2026-27"]
    assert out[1].failed is not None and "2526/E0.csv" in out[1].failed
    assert (out[0].inserted, out[2].inserted) == (1, 2)
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 3
