from datetime import datetime, timezone

import pandas as pd
import pytest

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.evaluate.counts import (
    CountSettings,
    count_fingerprint,
    count_verdict,
    load_count_settings,
    replay_counts,
    save_count_settings,
    tune_counts,
)
from fpred.evaluate.report import BEATS, NOT_YET
from fpred.models.counts import SHRINK_GRID, STATS
from tests.synthetic import add_stats, simulate_league

NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)
SEASONS = ["2021-22", "2022-23", "2023-24", "2024-25"]


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    league = add_stats(simulate_league(seasons=5, start_year=2020)[0])
    conn = connect(tmp_path_factory.mktemp("counts") / "football.db")
    init_db(conn)
    upsert_matches(conn, league, "football_data_uk", NOW)
    yield conn
    conn.close()


@pytest.fixture(scope="module")
def result(conn):
    return tune_counts(conn, "E0", SEASONS[:2], SEASONS[2:], NOW)


def test_replay_gives_one_row_per_match_and_stat_using_earlier_matches_only(conn) -> None:
    rows = replay_counts(conn, "E0", ["2023-24"], {"corners": (10.0,)})
    assert set(rows["stat"]) == {"corners"}
    assert len(rows) == 380
    assert (rows["fitted_as_of"] <= rows["match_date"]).all()
    assert rows["mean"].between(3, 25).all()
    assert (rows["actual"] >= 0).all()


def test_replay_skips_a_season_with_too_little_history(conn) -> None:
    rows = replay_counts(conn, "E0", ["2020-21"], {"corners": (10.0,)})
    # the first weeks have fewer than 150 earlier matches
    assert 0 < len(rows) < 380


def test_shrink_is_chosen_from_the_grid_for_every_stat(result) -> None:
    assert set(result.settings.shrinks) == set(STATS)
    assert all(value in SHRINK_GRID for value in result.settings.shrinks.values())
    assert result.settings.tuning_seasons == SEASONS[:2]
    assert result.settings.test_seasons == SEASONS[2:]


def test_team_driven_stats_beat_guessing_and_flat_ones_do_not(result) -> None:
    verdicts = result.settings.verdicts
    assert set(verdicts) == set(STATS)           # one verdict per statistic, not per line
    assert verdicts["shots"] == BEATS
    assert verdicts["fouls"] == NOT_YET and verdicts["reds"] == NOT_YET
    table = result.stats
    assert {"stat", "matches", "model_log_loss", "base_log_loss", "edge", "edge_se",
            "verdict"} <= set(table)
    shots = table.set_index("stat").loc["shots"]
    assert shots["edge"] + 2 * shots["edge_se"] < 0
    assert shots["model_log_loss"] < shots["base_log_loss"]
    assert result.lines["happened"].between(0.05, 0.95).all()   # the per-line table is for reading


def test_every_line_of_a_statistic_shares_its_verdict(result) -> None:
    settings = result.settings
    assert count_verdict(settings, "shots_over_22.5") == BEATS
    assert count_verdict(settings, "shots_under_99.5") == BEATS
    assert count_verdict(settings, "fouls_over_20.5") == NOT_YET
    assert count_verdict(settings, "woodwork_over_0.5") == NOT_YET
    assert count_verdict(None, "shots_over_22.5") == NOT_YET


def test_settings_round_trip_and_are_refused_for_another_league_or_model(result, tmp_path) -> None:
    path = tmp_path / "count_settings_E0.json"
    save_count_settings(result.settings, path)
    assert load_count_settings(path, "E0") == result.settings
    assert load_count_settings(path, "SP1") is None
    assert load_count_settings(tmp_path / "missing.json", "E0") is None
    other = CountSettings(**{**result.settings.__dict__, "model": {"version": "something else"}})
    save_count_settings(other, path)
    assert load_count_settings(path, "E0") is None
    assert result.settings.model == count_fingerprint()


def test_no_matches_to_replay_is_an_error(conn) -> None:
    with pytest.raises(ValueError):
        tune_counts(conn, "SP1", SEASONS[:2], SEASONS[2:], NOW)
