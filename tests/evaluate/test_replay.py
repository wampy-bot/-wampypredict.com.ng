from datetime import datetime, timezone

import pandas as pd

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.evaluate.replay import replay
from tests.synthetic import simulate_league

NOW = datetime(2026, 11, 8, tzinfo=timezone.utc)


def league_db(path, df):
    conn = connect(path / "r.db"); init_db(conn)
    upsert_matches(conn, df, "football_data_uk", NOW)
    return conn


def test_every_match_predicted_from_the_past_only(tmp_path) -> None:
    conn = league_db(tmp_path, simulate_league(seasons=3)[0])
    out = replay(conn, "E0", ["2022-23"])
    assert len(out) == 380
    fitted = pd.to_datetime(out.fitted_as_of)
    assert (fitted.dt.day_of_week == 0).all()
    assert (fitted <= pd.to_datetime(out.match_date)).all()
    assert ((out.home + out.draw + out.away - 1).abs() < 1e-9).all()
    assert {"either_half_over_2.5", "home_any_half_over_2.5", "ht_home"} <= set(out.columns)


def test_changing_a_later_score_does_not_change_earlier_predictions(tmp_path) -> None:
    df = simulate_league(seasons=3)[0]
    before = replay(league_db(tmp_path / "a", df), "E0", ["2022-23"])
    last = df.index[-1]
    df.loc[last, ["home_goals", "away_goals"]] = [9, 0]
    after = replay(league_db(tmp_path / "b", df), "E0", ["2022-23"])
    earlier = before.match_date < df.loc[last, "match_date"]
    assert before[earlier].home.equals(after[earlier].home)


def test_replay_passes_the_prior_strength_on(tmp_path) -> None:
    conn = league_db(tmp_path, simulate_league(seasons=3)[0])
    loose = replay(conn, "E0", ["2022-23"], prior_strength=0.5)
    tight = replay(conn, "E0", ["2022-23"], prior_strength=50.0)
    assert not loose.home.equals(tight.home)


def test_weeks_with_too_little_history_are_skipped(tmp_path) -> None:
    conn = league_db(tmp_path, simulate_league(seasons=1)[0])
    out = replay(conn, "E0", ["2020-21"], min_training=150)
    assert len(out) == 230                         # rounds 16-38: 150+ earlier matches
    assert out.match_date.min() > "2020-11-01"


def test_promoted_team_is_predicted_and_flagged(tmp_path) -> None:
    df = simulate_league(seasons=3)[0]
    newest = df.season == "2022-23"
    df.loc[newest, ["home_team", "away_team"]] = (
        df.loc[newest, ["home_team", "away_team"]].replace("T00", "Promoted FC"))
    out = replay(league_db(tmp_path, df), "E0", ["2022-23"])
    first = out[out.home_team == "Promoted FC"].iloc[0]
    assert first.home_known == False  # noqa: E712 (numpy bool)
    assert 0 < first.home < 1
