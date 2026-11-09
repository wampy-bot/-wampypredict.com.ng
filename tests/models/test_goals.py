from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.models.goals import (
    DEFAULT_FIRST_HALF_SHARE,
    GoalsParams,
    first_half_share,
    fit_goals,
    score_grid,
    training_matches,
)
from fpred.markets.goals_markets import goal_markets
from fpred.sources.football_data_uk import parse_matches_csv
from tests.samples import NEW
from tests.synthetic import simulate_league


def as_training(df: pd.DataFrame) -> pd.DataFrame:
    return df[["match_date", "home_team", "away_team", "home_goals", "away_goals"]]


def test_fit_recovers_known_strengths() -> None:
    df, true_attack, _ = simulate_league(seasons=3)
    p = fit_goals(as_training(df), as_of=date(2023, 7, 1), xi=0.0)
    assert abs(p.home - 0.25) < 0.08
    teams = sorted(true_attack)
    assert np.corrcoef([p.attack[t] for t in teams], [true_attack[t] for t in teams])[0, 1] > 0.9


def test_matches_on_or_after_as_of_are_ignored() -> None:
    df = as_training(simulate_league(seasons=2)[0])
    future = pd.DataFrame([{"match_date": "2022-07-01", "home_team": "T00", "away_team": "T19",
                            "home_goals": 9, "away_goals": 0}])
    a = fit_goals(df, as_of=date(2022, 7, 1))
    b = fit_goals(pd.concat([df, future], ignore_index=True), as_of=date(2022, 7, 1))
    assert a == b


def test_recent_matches_count_more() -> None:
    df = as_training(simulate_league(seasons=3)[0]).copy()
    old = df["match_date"] < "2021-07-01"
    df.loc[old & (df.home_team == "T00"), "home_goals"] += 4     # T00 scored freely 3 years ago
    with_decay = fit_goals(df, as_of=date(2023, 7, 1), xi=0.0019).attack["T00"]
    without = fit_goals(df, as_of=date(2023, 7, 1), xi=0.0).attack["T00"]
    assert with_decay < without


def test_grid_is_a_distribution_and_rho_lifts_low_draws() -> None:
    base = GoalsParams({"A": 0.1, "B": -0.1}, {"A": -0.1, "B": 0.1}, 0.25, 0.0, date(2026, 1, 1))
    tilted = GoalsParams(base.attack, base.defence, 0.25, -0.1, base.as_of)
    g0, g1 = score_grid(base, "A", "B"), score_grid(tilted, "A", "B")
    assert g0.shape == (11, 11) and abs(g0.sum() - 1) < 1e-9 and abs(g1.sum() - 1) < 1e-9
    assert g1[0, 0] > g0[0, 0] and g1[1, 1] > g0[1, 1] and g1[1, 0] < g0[1, 0]


def test_extreme_strengths_still_give_a_valid_grid() -> None:
    p = GoalsParams({"A": 2.5, "B": -2.5}, {"A": -2.5, "B": 2.5}, 0.3, 0.2, date(2026, 1, 1))
    g = score_grid(p, "A", "B")
    assert np.isfinite(g).all() and (g >= 0).all() and abs(g.sum() - 1) < 1e-9


def test_unseen_team_gets_the_weak_team_prior() -> None:
    attack = {"A": 0.3, "B": 0.1, "C": -0.1, "D": -0.2, "E": -0.3}
    defence = {"A": -0.3, "B": -0.1, "C": 0.1, "D": 0.2, "E": 0.3}
    p = GoalsParams(attack, defence, 0.25, 0.0, date(2026, 1, 1))
    att, dfc, known = p.rating("Newcomers")
    assert known is False
    assert abs(att - (-0.2)) < 1e-12 and abs(dfc - 0.2) < 1e-12   # mean of C, D, E
    assert p.rating("A") == (0.3, -0.3, True)


def test_stronger_prior_pulls_ratings_together() -> None:
    df = as_training(simulate_league(seasons=3)[0])
    loose = fit_goals(df, as_of=date(2023, 7, 1), prior_strength=0.5).attack
    tight = fit_goals(df, as_of=date(2023, 7, 1), prior_strength=50.0).attack
    assert max(tight.values()) - min(tight.values()) < max(loose.values()) - min(loose.values())


def test_a_team_with_one_bad_match_gets_a_sane_rating() -> None:
    df = as_training(simulate_league(seasons=2)[0])
    debut = pd.DataFrame([{"match_date": "2022-06-01", "home_team": "T19",
                           "away_team": "Promoted FC", "home_goals": 5, "away_goals": 0}])
    p = fit_goals(pd.concat([df, debut], ignore_index=True), as_of=date(2022, 7, 1))
    attack, defence, known = p.rating("Promoted FC")
    assert known is False                          # one match is "little data"
    assert -1.5 < attack < 0.3 and -0.3 < defence < 1.2
    home_win = goal_markets(score_grid(p, "Promoted FC", "T10"))["home"]
    assert 0.05 < home_win < 0.6
    assert p.rating("T10")[2] is True              # established teams are known


def test_first_half_share_of_goals(tmp_path) -> None:
    conn = connect(tmp_path / "h.db"); init_db(conn)
    upsert_matches(conn, parse_matches_csv(NEW.encode(), "E0", 2026), "football_data_uk",
                   datetime(2026, 11, 8, tzinfo=timezone.utc))
    # Arsenal 2-1 (half-time 1-0), Everton 0-0: 1 of 3 goals came before half-time
    assert first_half_share(conn, "E0", date(2026, 12, 1)) == pytest.approx(1 / 3)
    assert first_half_share(conn, "E0", date(2026, 1, 1)) == DEFAULT_FIRST_HALF_SHARE == 0.45


def test_training_matches_come_from_the_database_before_the_cut_off(tmp_path) -> None:
    conn = connect(tmp_path / "g.db"); init_db(conn)
    upsert_matches(conn, simulate_league(seasons=2)[0], "football_data_uk",
                   datetime(2026, 11, 8, tzinfo=timezone.utc))
    df = training_matches(conn, "E0", date(2021, 9, 1))
    assert list(df.columns) == ["match_date", "home_team", "away_team", "home_goals", "away_goals"]
    assert len(df) == 380 + 30                      # 2020-21 plus three Saturdays of 2021-22
    assert (df.match_date < "2021-09-01").all()
