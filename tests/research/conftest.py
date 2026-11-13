"""A stored toy league (two seasons, with corners, cards and fouls) for the research tests."""

from datetime import date, datetime, timezone

import pandas as pd
import pytest

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from tests.synthetic import add_stats, simulate_league

TODAY = date(2026, 6, 1)


def toy_league() -> pd.DataFrame:
    league = add_stats(simulate_league(seasons=2, start_year=2024)[0])
    league["referee"] = ["A Ref" if i % 2 else "B Ref" for i in range(len(league))]
    return league


def store(path, league: pd.DataFrame):
    conn = connect(path)
    init_db(conn)
    upsert_matches(conn, league, "football_data_uk", datetime(2026, 6, 1, tzinfo=timezone.utc))
    conn.close()
    return path


@pytest.fixture(scope="session")
def football_db(tmp_path_factory):
    return store(tmp_path_factory.mktemp("research") / "football.db", toy_league())
