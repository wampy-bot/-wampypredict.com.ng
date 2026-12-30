"""Expected goals read from bookmakers' average prices, in the goals model's own shape.

On 23,112 replayed matches (2023-24 to 2025-26) the prices known before kickoff beat the goals
model on 1X2 and over/under 2.5, and mixing the model in did not help. So where a match has
prices, the two expected-goals numbers and the low-score correction are the ones that give back
those prices, and every other goals market follows from them.

Nothing here is tuned per league, so it was judged once on all 22 leagues together (15,315
matches, 2024-25 and 2025-26): every market in ``PRICE_TESTED`` had a lower log loss than the
goals model and than always guessing its league's own average, by more than twice the noise.
Judge it again before changing anything in this file.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from functools import lru_cache

import numpy as np
from scipy.optimize import least_squares

from fpred.evaluate.metrics import implied_probabilities
from fpred.markets.goals_markets import market_mask
from fpred.models.goals import RHO_BOUNDS, GoalsParams, score_grid

PRICE_KEYS = ("home", "draw", "away", "over_2.5", "under_2.5")
PRICE_TESTED = frozenset((
    "1X2", "HT 1X2", "over_1.5", "over_2.5", "btts_yes", "home_over_0.5", "away_over_0.5",
    "h1_over_1.5", "either_half_over_2.5", "home_any_half_over_2.5", "away_any_half_over_2.5",
    "home_ah_-1.5", "home_ah_+1.5", "away_ah_-1.5", "away_ah_+1.5"))
_TARGETS = [market_mask(key, (11, 11)) for key in ("home", "away", "over_2.5")]  # score_grid's shape
_MAX_MISS = 0.02  # prices no score grid can match this closely are not trusted


def _params(home: str, away: str, as_of: date, theta) -> GoalsParams:
    return GoalsParams(attack={home: float(theta[0]), away: float(theta[1])},
                       defence={home: 0.0, away: 0.0}, home=0.0, rho=float(theta[2]), as_of=as_of)


@lru_cache(maxsize=4096)  # pages ask for the same matches again and again
def _solve(prices: tuple[float, ...]) -> tuple[float, float, float] | None:
    home, _, away = implied_probabilities(prices[:3])
    over, _ = implied_probabilities(prices[3:])
    wanted = np.array([home, away, over])

    def miss(theta: np.ndarray) -> np.ndarray:
        grid = score_grid(_params("h", "a", date.min, theta), "h", "a")
        return np.array([grid[mask].sum() for mask in _TARGETS]) - wanted

    low, high = np.log(0.05), np.log(8.0)
    fit = least_squares(miss, [0.35, 0.1, -0.05],
                        bounds=([low, low, RHO_BOUNDS[0]], [high, high, RHO_BOUNDS[1]]))
    return tuple(map(float, fit.x)) if np.abs(fit.fun).max() <= _MAX_MISS else None


def market_params(prices: Mapping[str, float], home: str, away: str,
                  as_of: date) -> GoalsParams | None:
    """The goals parameters behind ``prices`` (decimal odds by ``PRICE_KEYS``), or None when a
    price is missing or the prices make no sense together."""
    if any(not prices.get(key, 0) > 1 for key in PRICE_KEYS):
        return None
    theta = _solve(tuple(float(prices[key]) for key in PRICE_KEYS))
    return None if theta is None else _params(home, away, as_of, theta)
