from datetime import datetime, timezone

from fpred.db.connection import connect, init_db
from fpred.db.matches import season_counts, upsert_matches
from fpred.sources.football_data_uk import parse_matches_csv
from tests.samples import NEW

NOW = datetime(2026, 11, 7, tzinfo=timezone.utc)


def setup(tmp_path):
    conn = connect(tmp_path / "m.db"); init_db(conn)
    return conn, parse_matches_csv(NEW.encode(), "E0", 2026)


def test_second_load_adds_nothing(tmp_path) -> None:
    conn, df = setup(tmp_path)
    assert upsert_matches(conn, df, "football_data_uk", NOW).inserted == 2
    again = upsert_matches(conn, df, "football_data_uk", NOW)
    assert (again.inserted, again.updated) == (0, 2)
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 2


def test_corrected_score_updates_in_place(tmp_path) -> None:
    conn, df = setup(tmp_path)
    upsert_matches(conn, df, "football_data_uk", NOW)
    df.loc[0, "home_goals"] = 3
    upsert_matches(conn, df, "football_data_uk", NOW)
    row = conn.execute("SELECT home_goals, kickoff_utc, away_xg FROM matches "
                       "WHERE match_date = '2026-08-16'").fetchone()
    assert tuple(row) == (3, "2026-08-16T11:30:00Z", 0.92)


def test_missing_stats_stored_as_null_and_counts(tmp_path) -> None:
    conn, df = setup(tmp_path)
    df.loc[1, "home_corners"] = None
    upsert_matches(conn, df, "football_data_uk", NOW)
    assert conn.execute("SELECT home_corners FROM matches WHERE match_date = '2026-11-01'"
                        ).fetchone()[0] is None
    counts = season_counts(conn)
    assert counts.to_dict("records") == [{"competition": "E0", "season": "2026-27", "matches": 2,
                                          "first_date": "2026-08-16", "last_date": "2026-11-01"}]
