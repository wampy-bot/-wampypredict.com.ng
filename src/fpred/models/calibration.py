"""Per-market calibration: correct over- or under-confident yes/no predictions.

A Platt calibration maps a predicted chance p to sigmoid(a + b * logit(p)). With b < 1 it pulls
over-confident predictions back towards the middle; ``a`` corrects a level that is too high or
too low. Calibrations must be fitted on past predictions only (see ``fpred.evaluate.tuning``),
and a correction is kept only when the past predictions show clear miscalibration (spec 9.2).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from fpred.evaluate.outcomes import BINARY_MARKETS, outcome, usable_rows

MIN_SAMPLES = 200
EVIDENCE_THRESHOLD = 5.99  # deviance drop vs no correction: chi-square, 2 df, 5% level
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
# (smaller, larger): the first can never be more likely than the second. Listed bottom-up, so
# raising a market to fix one pair is carried up to the pairs above it.
ORDERING: tuple[tuple[str, str], ...] = (
    ("home_any_half_over_2.5", "either_half_over_2.5"),
    ("away_any_half_over_2.5", "either_half_over_2.5"),
    ("either_half_over_2.5", "over_2.5"),
    ("btts_yes", "home_over_0.5"),
    ("btts_yes", "away_over_0.5"),
    ("btts_yes", "over_1.5"),
    ("h1_over_1.5", "over_1.5"),
    ("over_2.5", "over_1.5"),
)


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, _EPS, 1 - _EPS)
    return np.log(p / (1 - p))


@dataclass(frozen=True)
class Platt:
    a: float
    b: float
    n: int                      # how many predictions it was checked on (0 = too few)
    deviance_drop: float = 0.0  # evidence for the correction; below the threshold = not applied

    def apply(self, p: np.ndarray) -> np.ndarray:
        """Calibrated chances, strictly between 0 and 1 (NaN stays NaN)."""
        z = self.a + self.b * _logit(np.asarray(p, dtype=float))
        return np.clip(1 / (1 + np.exp(-z)), _EPS, 1 - _EPS)


IDENTITY = Platt(0.0, 1.0, 0, 0.0)


def _negative_log_likelihood(a: float, b: float, x: np.ndarray, hit: np.ndarray) -> float:
    z = a + b * x
    return float(np.sum(np.logaddexp(0, z) - hit * z))


def fit_platt(p: np.ndarray, hit: np.ndarray) -> Platt:
    """Logistic regression of ``hit`` on logit(``p``), kept only if the evidence is clear."""
    p, hit = np.asarray(p, dtype=float), np.asarray(hit, dtype=float)
    keep = np.isfinite(p) & np.isfinite(hit)
    p, hit = p[keep], hit[keep]
    if len(p) < MIN_SAMPLES:
        return IDENTITY
    x = _logit(p)

    def objective(theta: np.ndarray) -> tuple[float, np.ndarray]:
        a, b = theta
        z = a + b * x
        value = _negative_log_likelihood(a, b, x, hit) + _PENALTY * (a**2 + (b - 1) ** 2)
        resid = 1 / (1 + np.exp(-z)) - hit
        grad = np.array([resid.sum() + 2 * _PENALTY * a,
                         (resid * x).sum() + 2 * _PENALTY * (b - 1)])
        return float(value), grad

    result = minimize(objective, np.array([0.0, 1.0]), jac=True, method="L-BFGS-B")
    a, b = float(result.x[0]), float(result.x[1])
    drop = 2 * (_negative_log_likelihood(0.0, 1.0, x, hit) - _negative_log_likelihood(a, b, x, hit))
    if drop <= EVIDENCE_THRESHOLD:
        return Platt(0.0, 1.0, int(len(p)), float(drop))
    return Platt(a, b, int(len(p)), float(drop))


def fit_calibrations(predictions: pd.DataFrame) -> dict[str, Platt]:
    """One calibration per market, checked on the rows where that market can be scored."""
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
    """A copy with calibrated markets, no impossible combinations, and consistent complements."""
    out = predictions.copy()
    for market, calibration in calibrations.items():
        if market in out.columns:
            out[market] = calibration.apply(out[market].to_numpy(dtype=float))
    for smaller, larger in ORDERING:
        if {smaller, larger} <= set(out.columns):
            out[larger] = np.maximum(out[larger], out[smaller])
    for market, complement in COMPLEMENTS.items():
        if {market, complement} <= set(out.columns):
            out[complement] = 1 - out[market]
    return out
