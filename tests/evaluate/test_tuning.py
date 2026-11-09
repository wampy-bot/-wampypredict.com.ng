from datetime import datetime, timezone

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.evaluate.tuning import (GoalsSettings, load_settings, save_settings, tune,
                                   verdict_for)
from fpred.models.calibration import CALIBRATED_MARKETS
from tests.synthetic import simulate_league

NOW = datetime(2026, 11, 9, tzinfo=timezone.utc)
TUNING, TEST, GRID = ["2020-21", "2021-22"], ["2022-23"], (0.5, 5.0)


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
    assert first.by_strength == second.by_strength
    assert first.settings.prior_strength == second.settings.prior_strength
    assert first.settings.calibrations == second.settings.calibrations
    assert all(c.n > 0 for c in first.settings.calibrations.values())  # every market checked


def test_lowest_tuning_log_loss_wins_and_every_market_gets_a_verdict(tmp_path) -> None:
    r = tune(league_db(tmp_path, simulate_league(seasons=6, start_year=2017)[0]),
             "E0", TUNING, TEST, NOW, grid=GRID)
    assert r.settings.prior_strength == min(r.by_strength, key=r.by_strength.get)
    assert {"1X2", "HT 1X2", *CALIBRATED_MARKETS} <= set(r.settings.verdicts)
    assert set(r.settings.verdicts.values()) <= {"tested: beats guessing", "not reliable yet"}


def test_settings_round_trip_and_bad_files(tmp_path) -> None:
    r = tune(league_db(tmp_path, simulate_league(seasons=6, start_year=2017)[0]),
             "E0", TUNING, TEST, NOW, grid=GRID)
    path = tmp_path / "goals_settings_E0.json"
    save_settings(r.settings, path)
    assert r.settings.competition == "E0"
    assert load_settings(path, "E0") == r.settings
    assert load_settings(path, "SP1") is None                      # another league's settings
    assert load_settings(tmp_path / "missing.json", "E0") is None
    path.write_text('{"calibrations": []}')
    assert load_settings(path, "E0") is None
    path.write_text("{not json")
    assert load_settings(path, "E0") is None


def test_settings_from_another_model_version_are_refused(tmp_path, monkeypatch) -> None:
    r = tune(league_db(tmp_path, simulate_league(seasons=6, start_year=2017)[0]),
             "E0", TUNING, TEST, NOW, grid=GRID)
    path = tmp_path / "goals_settings_E0.json"
    save_settings(r.settings, path)
    monkeypatch.setattr("fpred.evaluate.tuning.MODEL_VERSION", "something-newer")
    assert load_settings(path, "E0") is None


def test_verdict_for_defaults_to_not_reliable_yet() -> None:
    s = GoalsSettings("E0", 5.0, {}, {"1X2": "tested: beats guessing",
                                      "over_2.5": "not reliable yet"}, [], [], "", {})
    assert verdict_for(s, "draw") == "tested: beats guessing"      # part of 1X2
    assert verdict_for(s, "under_2.5") == "not reliable yet"       # complement of over_2.5
    assert verdict_for(s, "home_ah_-1.5") == "not reliable yet"    # never tested
    assert verdict_for(None, "home") == "not reliable yet"         # no settings at all
