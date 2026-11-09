from datetime import datetime, timezone

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.evaluate.tuning import load_settings, save_settings, tune
from fpred.models.calibration import CALIBRATED_MARKETS
from tests.synthetic import simulate_league

NOW = datetime(2026, 11, 9, tzinfo=timezone.utc)
TUNING, TEST, GRID = ["2020-21", "2021-22"], ["2022-23"], (0.5, 5.0)
HALF_MARKETS = {"h1_over_1.5", "either_half_over_2.5", "home_any_half_over_2.5",
                "away_any_half_over_2.5"}


def league_db(path, df):
    conn = connect(path / "t.db"); init_db(conn)
    upsert_matches(conn, df, "football_data_uk", NOW)
    return conn


def test_tuning_never_looks_at_the_test_seasons(tmp_path) -> None:
    df = simulate_league(seasons=6, start_year=2017)[0]
    first = tune(league_db(tmp_path / "a", df), "E0", TUNING, TEST, NOW, grid=GRID)
    test_rows = df.season == "2022-23"
    df.loc[test_rows, "home_goals"] = df.loc[test_rows, "home_goals"] + 3
    second = tune(league_db(tmp_path / "b", df), "E0", TUNING, TEST, NOW, grid=GRID)
    assert first.settings.prior_strength == second.settings.prior_strength
    assert first.settings.calibrations == second.settings.calibrations


def test_lowest_tuning_log_loss_wins_and_every_market_gets_a_verdict(tmp_path) -> None:
    r = tune(league_db(tmp_path, simulate_league(seasons=6, start_year=2017)[0]),
             "E0", TUNING, TEST, NOW, grid=GRID)
    assert r.settings.prior_strength == min(r.by_strength, key=r.by_strength.get)
    # the simulated league has no half-time scores, so half markets get no verdict here
    assert {"1X2", *CALIBRATED_MARKETS} - HALF_MARKETS <= set(r.settings.verdicts)
    assert set(r.settings.verdicts.values()) <= {"tested: beats guessing", "not reliable yet"}


def test_settings_round_trip_and_bad_files(tmp_path) -> None:
    r = tune(league_db(tmp_path, simulate_league(seasons=6, start_year=2017)[0]),
             "E0", TUNING, TEST, NOW, grid=GRID)
    path = tmp_path / "goals_settings.json"
    save_settings(r.settings, path)
    assert load_settings(path) == r.settings
    assert load_settings(tmp_path / "missing.json") is None
    path.write_text("{not json")
    assert load_settings(path) is None
