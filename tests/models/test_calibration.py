import numpy as np
import pandas as pd
import pytest

from fpred.models.calibration import (COMPLEMENTS, IDENTITY, ORDERING, Platt,
                                      apply_calibrations, fit_calibrations, fit_platt)

rng = np.random.default_rng(11)


def logit(p):
    return np.log(p / (1 - p))


def test_fit_recovers_an_overconfident_slope() -> None:
    p = rng.uniform(0.05, 0.95, 5000)
    truth = 1 / (1 + np.exp(-(0.4 + 0.5 * logit(p))))
    c = fit_platt(p, rng.random(5000) < truth)
    assert c.b == pytest.approx(0.5, abs=0.1) and c.a == pytest.approx(0.4, abs=0.15)


def test_well_calibrated_input_is_left_alone() -> None:
    p = rng.uniform(0.05, 0.95, 5000)
    c = fit_platt(p, rng.random(5000) < p)
    assert c.b == pytest.approx(1.0, abs=0.1) and c.a == pytest.approx(0.0, abs=0.1)


def test_too_few_samples_means_no_calibration() -> None:
    assert fit_platt(np.array([0.3, 0.6]), np.array([0, 1])) == IDENTITY


def test_zero_and_one_stay_inside_the_open_interval() -> None:
    out = Platt(0.2, 0.7, 500).apply(np.array([0.0, 1.0, np.nan]))
    assert np.isfinite(out[:2]).all() and (out[:2] > 0).all() and (out[:2] < 1).all()


def test_calibrated_markets_stay_consistent() -> None:
    df = pd.DataFrame({"over_1.5": [0.6], "under_1.5": [0.4],
                       "over_2.5": [0.7], "under_2.5": [0.3]})
    out = apply_calibrations(df, {"over_1.5": IDENTITY, "over_2.5": IDENTITY})
    assert out["over_1.5"].iloc[0] == pytest.approx(0.7)
    assert out["under_1.5"].iloc[0] == pytest.approx(0.3)
    assert (out["over_2.5"] + out["under_2.5"]).iloc[0] == pytest.approx(1)


def test_half_markets_are_fitted_only_on_rows_with_half_time_scores() -> None:
    n = 400
    df = pd.DataFrame({"match_id": range(n), "home_goals": [2] * n, "away_goals": [1] * n,
                       "ht_home_goals": [1] * (n // 2) + [None] * (n // 2),
                       "ht_away_goals": [1] * (n // 2) + [None] * (n // 2),
                       "h1_over_1.5": rng.uniform(0.2, 0.8, n)})
    calibration = fit_calibrations(df)["h1_over_1.5"]
    assert calibration.n == n // 2
    assert np.isfinite([calibration.a, calibration.b]).all()   # every outcome was the same


def test_calibration_is_kept_only_with_evidence() -> None:
    p = rng.uniform(0.05, 0.95, 300)
    c = fit_platt(p, rng.random(300) < p)            # already well calibrated
    assert (c.a, c.b) == (0.0, 1.0) and c.n == 300 and c.deviance_drop < 5.99


def test_no_impossible_combinations_after_calibration() -> None:
    n = 500
    cols = sorted({m for pair in ORDERING for m in pair}
                  | set(COMPLEMENTS) | set(COMPLEMENTS.values()))
    df = pd.DataFrame({c: rng.uniform(0.01, 0.99, n) for c in cols})
    shrink = Platt(0.3, 0.6, 1000, 50.0)
    out = apply_calibrations(df, {m: shrink for m in COMPLEMENTS})
    for smaller, larger in ORDERING:
        assert (out[smaller] <= out[larger] + 1e-12).all(), (smaller, larger)
    for market, complement in COMPLEMENTS.items():
        assert np.allclose(out[market] + out[complement], 1), market
