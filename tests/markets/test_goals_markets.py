from datetime import date

import numpy as np
import pytest
from scipy.stats import poisson

from fpred.markets.goals_markets import goal_markets, half_markets
from fpred.models.goals import GoalsParams


def test_markets_from_a_known_grid() -> None:
    grid = np.zeros((4, 4))
    grid[0, 0], grid[1, 0], grid[1, 1], grid[3, 0] = 0.2, 0.3, 0.3, 0.2
    m = goal_markets(grid)
    expected = {
        "home": 0.5, "draw": 0.5, "away": 0.0, "1X": 1.0, "X2": 0.5, "12": 0.5,
        "over_1.5": 0.5, "under_1.5": 0.5, "over_2.5": 0.2, "under_2.5": 0.8,
        "btts_yes": 0.3, "btts_no": 0.7, "home_over_0.5": 0.8, "away_over_0.5": 0.3,
        "home_ah_-0.5": 0.5, "home_ah_-1.5": 0.2, "home_ah_-2.5": 0.2, "home_ah_+0.5": 1.0,
        "away_ah_+0.5": 0.5, "away_ah_+1.5": 0.8, "away_ah_+2.5": 0.8, "away_ah_+3.5": None,
    }
    for key, value in expected.items():
        if value is None:
            assert key not in m
        else:
            assert m[key] == pytest.approx(value), key


def test_half_markets_stay_valid_at_extreme_strengths() -> None:
    for s in (2.5, 4.0):
        p = GoalsParams({"A": s, "B": -s}, {"A": -s, "B": s}, 0.3, 0.0, date(2026, 1, 1))
        m = half_markets(p, "A", "B", first_half_share=0.45)
        assert all(np.isfinite(v) for v in m.values())
        assert m["ht_home"] + m["ht_draw"] + m["ht_away"] == pytest.approx(1)
        assert m["h1_more_goals"] + m["h2_more_goals"] + m["halves_equal"] == pytest.approx(1)


def test_half_markets_split_goals_by_the_first_half_share() -> None:
    p = GoalsParams({"A": 0.0, "B": 0.0}, {"A": 0.0, "B": 0.0}, float(np.log(1.5)), 0.0,
                    date(2026, 1, 1))                       # lam 1.5, mu 1.0 -> 2.5 goals a match
    m = half_markets(p, "A", "B", first_half_share=0.45)
    first, second = 2.5 * 0.45, 2.5 * 0.55
    assert m["h1_over_3.5"] == pytest.approx(1 - poisson.cdf(3, first))
    assert m["h2_over_0.5"] == pytest.approx(1 - poisson.pmf(0, second))
    assert m["either_half_over_3.5"] == pytest.approx(
        1 - poisson.cdf(3, first) * poisson.cdf(3, second))
    # owner's market: "3 goals in any half" = Yes when either half has 3 or more goals
    assert m["either_half_over_2.5"] == pytest.approx(
        1 - poisson.cdf(2, first) * poisson.cdf(2, second))
    assert m["no_half_over_2.5"] == pytest.approx(poisson.cdf(2, first) * poisson.cdf(2, second))
    assert m["either_half_over_2.5"] + m["no_half_over_2.5"] == pytest.approx(1)
    # owner's single-team version: one team scores 3 or more in the first or the second half
    home_1, home_2, away_1, away_2 = 1.5 * 0.45, 1.5 * 0.55, 1.0 * 0.45, 1.0 * 0.55
    assert m["home_any_half_over_2.5"] == pytest.approx(
        1 - poisson.cdf(2, home_1) * poisson.cdf(2, home_2))
    assert m["away_any_half_over_2.5"] == pytest.approx(
        1 - poisson.cdf(2, away_1) * poisson.cdf(2, away_2))
    assert m["home_any_half_over_2.5"] + m["home_no_half_over_2.5"] == pytest.approx(1)
    assert m["home_h2_over_0.5"] == pytest.approx(1 - poisson.pmf(0, home_2))
    assert m["home_any_half_over_2.5"] > m["away_any_half_over_2.5"]
    assert m["h1_over_1.5"] + m["h1_under_1.5"] == pytest.approx(1)
    assert m["ht_home"] + m["ht_draw"] + m["ht_away"] == pytest.approx(1)
    assert m["h1_more_goals"] + m["h2_more_goals"] + m["halves_equal"] == pytest.approx(1)
    assert m["h2_more_goals"] > m["h1_more_goals"]          # 55% of goals come after half-time


def _any_grid() -> np.ndarray:
    rng = np.random.default_rng(3)
    grid = rng.random((11, 11))
    return grid / grid.sum()


def test_every_full_match_market_has_a_mask_that_gives_the_same_chance() -> None:
    from fpred.markets.goals_markets import market_mask
    grid = _any_grid()
    for key, chance in goal_markets(grid).items():
        mask = market_mask(key, grid.shape)
        assert mask is not None, key
        assert float(grid[mask].sum()) == pytest.approx(chance), key


def test_half_markets_and_nonsense_have_no_mask() -> None:
    from fpred.markets.goals_markets import market_mask
    for key in ("ht_home", "h1_over_1.5", "either_half_over_2.5", "score_x-1", "score_99-0", "?"):
        assert market_mask(key, (11, 11)) is None, key


def test_an_exact_score_mask_is_one_cell() -> None:
    from fpred.markets.goals_markets import market_mask
    grid = _any_grid()
    assert float(grid[market_mask("score_2-1", grid.shape)].sum()) == pytest.approx(grid[2, 1])


def test_top_scores_are_the_likeliest_exact_scores_in_order() -> None:
    from fpred.markets.goals_markets import top_scores
    grid = np.full((11, 11), 0.001)
    grid[1, 1], grid[2, 1], grid[1, 0], grid[10, 10] = 0.12, 0.10, 0.11, 0.5  # 10+ is not exact
    assert top_scores(grid, 3) == [(1, 1, 0.12), (1, 0, 0.11), (2, 1, 0.10)]
