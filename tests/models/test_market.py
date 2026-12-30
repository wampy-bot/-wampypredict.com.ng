from datetime import date

import pytest

from fpred.evaluate.metrics import implied_probabilities
from fpred.markets.goals_markets import goal_markets
from fpred.models.goals import expected_goals, score_grid
from fpred.models.market import market_params

DAY = date(2026, 12, 30)
PRICES = {"home": 1.95, "draw": 3.6, "away": 3.9, "over_2.5": 1.85, "under_2.5": 1.95}


@pytest.mark.parametrize("prices", [
    PRICES,
    {"home": 1.12, "draw": 9.0, "away": 19.0, "over_2.5": 1.3, "under_2.5": 3.4},
    {"home": 6.94, "draw": 4.76, "away": 1.41, "over_2.5": 1.6, "under_2.5": 2.25},
])
def test_the_grid_gives_back_the_prices_without_the_margin(prices) -> None:
    markets = goal_markets(score_grid(market_params(prices, "A", "B", DAY), "A", "B"))
    home, draw, away = implied_probabilities([prices["home"], prices["draw"], prices["away"]])
    over, _ = implied_probabilities([prices["over_2.5"], prices["under_2.5"]])
    assert [markets[k] for k in ("home", "draw", "away", "over_2.5")] == pytest.approx(
        [home, draw, away, over], abs=0.02)


def test_the_favourite_is_expected_to_score_more() -> None:
    lam, mu = expected_goals(market_params(PRICES, "A", "B", DAY), "A", "B")
    assert lam > mu


@pytest.mark.parametrize("change", [
    {"draw": None}, {"home": 1.0}, {"over_2.5": float("nan")},
    {"home": 1.05, "draw": 1.05, "away": 50.0},
])
def test_missing_or_impossible_prices_give_nothing(change) -> None:
    prices = {k: v for k, v in {**PRICES, **change}.items() if v is not None}
    assert market_params(prices, "A", "B", DAY) is None
