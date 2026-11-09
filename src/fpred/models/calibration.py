"""Per-market calibration: correct over- or under-confident yes/no predictions.

A Platt calibration maps a predicted chance p to sigmoid(a + b * logit(p)). With b < 1 it pulls
over-confident predictions back towards the middle; ``a`` corrects a level that is too high or
too low. Calibrations must be fitted on past predictions only (see ``fpred.evaluate.tuning``).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from fpred.evaluate.outcomes import BINARY_MARKETS, outcome, usable_rows

MIN_SAMPLES = 200
_EPS = 1e-6
_PENALTY = 0.001  # keeps the fit finite when every outcome is the same

CALIBRATED_MARKETS: tuple[str, ...] = BINARY_MARKETS
COMPLEMENTS: dict[str, str] = {
    "over_1.5": "under_1.5",
    "over_2.5": "under_2.5",
    "btts_yes": "btts_no",
    "h1_over_1.5": "h1_under_1.5",
    "either_half_over_2.5": "no_half_over_2.5",
    "home_any_half_over_2.5": "home_no_half_over_2.5",
    "away_any_half_over_2.5": "away_no_half_over_2.5",
}


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, _EPS, 1 - _EPS)
    return np.log(p / (1 - p))


@dataclass(frozen=True)
class Platt:
    a: float
    b: float
    n: int  # how many predictions it was fitted on (0 = not fitted)

    def apply(self, p: np.ndarray) -> np.ndarray:
        """Calibrated chances, strictly between 0 and 1 (NaN stays NaN)."""
        z = self.a + self.b * _logit(np.asarray(p, dtype=float))
        return np.clip(1 / (1 + np.exp(-z)), _EPS, 1 - _EPS)


IDENTITY = Platt(0.0, 1.0, 0)


def fit_platt(p: np.ndarray, hit: np.ndarray) -> Platt:
    """Maximum-likelihood logistic regression of ``hit`` on logit(``p``)."""
    p, hit = np.asarray(p, dtype=float), np.asarray(hit, dtype=float)
    keep = np.isfinite(p) & np.isfinite(hit)
    p, hit = p[keep], hit[keep]
    if len(p) < MIN_SAMPLES:
        return IDENTITY
    x = _logit(p)

    def objective(theta: np.ndarray) -> tuple[float, np.ndarray]:
        a, b = theta
        z = a + b * x
        # -log likelihood of a logistic model, written stably with logaddexp
        value = np.sum(np.logaddexp(0, z) - hit * z) + _PENALTY * (a**2 + (b - 1) ** 2)
        resid = 1 / (1 + np.exp(-z)) - hit
        grad = np.array([resid.sum() + 2 * _PENALTY * a,
                         (resid * x).sum() + 2 * _PENALTY * (b - 1)])
        return float(value), grad

    result = minimize(objective, np.array([0.0, 1.0]), jac=True, method="L-BFGS-B")
    return Platt(float(result.x[0]), float(result.x[1]), int(len(p)))


def fit_calibrations(predictions: pd.DataFrame) -> dict[str, Platt]:
    """One calibration per market, fitted on the rows where that market can be scored."""
    calibrations = {}
    for market in CALIBRATED_MARKETS:
        rows = usable_rows(predictions, market)
        if rows.empty:
            calibrations[market] = IDENTITY
            continue
        calibrations[market] = fit_platt(rows[market].to_numpy(dtype=float),
                                         outcome(rows, market))
    return calibrations


def apply_calibrations(predictions: pd.DataFrame,
                       calibrations: dict[str, Platt]) -> pd.DataFrame:
    """A copy with calibrated markets, consistent complements, and over 1.5 >= over 2.5."""
    out = predictions.copy()
    for market, calibration in calibrations.items():
        if market not in out.columns:
            continue
        out[market] = calibration.apply(out[market].to_numpy(dtype=float))
        if COMPLEMENTS.get(market) in out.columns:
            out[COMPLEMENTS[market]] = 1 - out[market]
    if {"over_1.5", "over_2.5"} <= set(out.columns):
        out["over_1.5"] = np.maximum(out["over_1.5"], out["over_2.5"])
        if "under_1.5" in out.columns:
            out["under_1.5"] = 1 - out["over_1.5"]
    return out
