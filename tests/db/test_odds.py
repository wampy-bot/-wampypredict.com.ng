from datetime import datetime, timezone

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.db.odds import benchmark_odds, upsert_odds
from fpred.sources.football_data_uk import parse_matches_csv, parse_odds_csv
from tests.samples import NEW, NEW_ODDS

NOW = datetime(2026, 11, 8, tzinfo=timezone.utc)


def loaded(tmp_path):
    conn = connect(tmp_path / "o.db"); init_db(conn)
    upsert_matches(conn, parse_matches_csv(NEW.encode(), "E0", 2026), "football_data_uk", NOW)
    return conn, parse_odds_csv(NEW_ODDS.encode(), "E0", 2026)


def test_loading_twice_does_not_duplicate(tmp_path) -> None:
    conn, odds = loaded(tmp_path)
    assert upsert_odds(conn, odds, "football_data_uk") == 15
    assert upsert_odds(conn, odds, "football_data_uk") == 15
    assert conn.execute("SELECT COUNT(*) FROM odds").fetchone()[0] == 15


def test_odds_for_unknown_matches_are_skipped(tmp_path) -> None:
    conn, odds = loaded(tmp_path)
    odds.loc[odds.home_team == "Everton", "match_date"] = "2026-11-02"
    assert upsert_odds(conn, odds, "football_data_uk") == 10


def test_benchmark_prefers_complete_closing_prices(tmp_path) -> None:
    conn, odds = loaded(tmp_path)
    upsert_odds(conn, odds, "football_data_uk")
    b = benchmark_odds(conn, "E0", ["2026-27"])
    arsenal_ou = b[(b.market == "OU2.5") & (b.price.isin([1.75, 2.10, 1.80, 2.05]))]
    assert sorted(arsenal_ou.price) == [1.75, 2.10]          # closing used
    everton_1x2 = b[(b.market == "1X2") & (b.price.isin([2.55, 3.20, 2.85, 2.60, 2.80]))]
    assert sorted(everton_1x2.price) == [2.55, 2.85, 3.20]    # closing is complete for 1X2
    assert b[b.market == "OU2.5"].shape[0] == 2               # Everton has no usable O/U pair
