"""Loading stored results for the league pages, and the cache that keeps the pages fast."""

import os
from datetime import date

import pandas as pd

from fpred.db.connection import connect
from fpred.research.cache import ResearchCache
from fpred.research.data import load_matches, team_rows
from tests.research.conftest import TODAY


def test_matches_are_loaded_with_their_counts_and_only_before_today(football_db) -> None:
    conn = connect(football_db)
    try:
        matches = load_matches(conn, ("E0", "SP1"), TODAY)
        early = load_matches(conn, ("E0",), date(2024, 9, 1))
        nothing = load_matches(conn, (), TODAY)
    finally:
        conn.close()
    assert len(matches) == 760 and set(matches["competition"]) == {"E0"}
    assert matches["match_date"].is_monotonic_increasing
    assert matches["home_corners"].dtype == float and matches["referee"].notna().all()
    assert early["match_date"].max() < "2024-09-01" and len(early) == 40
    conn = connect(football_db)
    try:
        on_match_day = load_matches(conn, ("E0",), date(2024, 8, 31))  # a round is played today
    finally:
        conn.close()
    assert len(on_match_day) == 30                               # today's games do not count
    assert nothing.empty


def test_each_match_becomes_one_row_per_team_from_that_teams_side() -> None:
    match = pd.DataFrame([{
        "match_id": 1, "competition": "E0", "season": "2025-26", "match_date": "2025-08-16",
        "home_team": "A", "away_team": "B", "home_goals": 2.0, "away_goals": 1.0,
        "home_corners": 7.0, "away_corners": 3.0, "home_yellows": 1.0, "away_yellows": 4.0,
        "referee": "R"}])
    rows = team_rows(match).set_index("team")
    assert rows.loc["A", ["venue", "opponent", "gf", "ga", "result"]].tolist() == [
        "home", "B", 2.0, 1.0, "W"]
    assert rows.loc["B", ["venue", "gf", "ga", "result"]].tolist() == ["away", 1.0, 2.0, "L"]
    assert (rows.loc["B", "corners_for"], rows.loc["B", "corners_against"]) == (3.0, 7.0)
    assert rows.loc["A", "yellows_against"] == 4.0
    assert pd.isna(rows.loc["A", "fouls_for"])                 # not stored: missing, not zero


def test_the_cache_works_things_out_once_until_the_database_changes(football_db) -> None:
    cache = ResearchCache(football_db, ("E0",))
    first = cache.get(TODAY)
    assert first.season("E0") == "2025-26" and first.season("SP1") is None
    calls = []
    first.memo("x", lambda: calls.append(1) or 5)
    assert first.memo("x", lambda: calls.append(1) or 6) == 5 and calls == [1]
    assert cache.get(TODAY) is first                           # reused
    assert cache.get(date(2026, 6, 2)) is not first            # a new day
    stamp = os.stat(football_db).st_mtime_ns
    os.utime(football_db, ns=(stamp + 10**9, stamp + 10**9))  # the daily job wrote to it
    later = cache.get(TODAY)
    assert later is not first
    assert ResearchCache(football_db.parent / "missing.db", ("E0",)).get(TODAY) is None


def test_new_bookmaker_prices_drop_the_kept_predictions(football_db) -> None:
    prices = {"home": 2.0}
    cache = ResearchCache(football_db, ("E0",), lambda: dict(prices))
    first = cache.get(TODAY)
    assert cache.get(TODAY) is first
    prices["home"] = 1.8
    assert cache.get(TODAY) is not first
