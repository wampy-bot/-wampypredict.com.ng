"""Every goal market from the goals model.

Full-match markets are sums over one score grid, so they never contradict each other. Half
markets split each team's expected goals between the halves by the league's first-half share
of goals, treating the halves as independent (an approximation: no low-score correction).
"""

from __future__ import annotations

import numpy as np
from scipy.stats import poisson

from fpred.models.goals import GoalsParams, expected_goals

HANDICAP_LINES: tuple[float, ...] = (-2.5, -1.5, -0.5, 0.5, 1.5, 2.5)
HALF_LINES: tuple[float, ...] = (0.5, 1.5, 2.5, 3.5)
_HALF_TOTAL_CAP = 40  # the last cell means "this many goals or more", so nothing is lost


def _pmf_with_tail(rate: float, cap: int = _HALF_TOTAL_CAP) -> np.ndarray:
    """Poisson chances of 0..cap goals, where the last cell is "cap or more"."""
    p = poisson.pmf(np.arange(cap + 1), rate)
    p[-1] = poisson.sf(cap - 1, rate)
    return p


def goal_markets(grid: np.ndarray) -> dict[str, float]:
    """Full-match markets from a score grid (rows home goals, columns away goals)."""
    home_goals = np.arange(grid.shape[0])[:, None]
    away_goals = np.arange(grid.shape[1])[None, :]
    total = home_goals + away_goals

    def chance(mask: np.ndarray) -> float:
        return float(grid[np.broadcast_to(mask, grid.shape)].sum())

    home, draw, away = chance(home_goals > away_goals), chance(home_goals == away_goals), chance(
        home_goals < away_goals)
    markets = {
        "home": home, "draw": draw, "away": away,
        "1X": home + draw, "X2": draw + away, "12": home + away,
        "over_1.5": chance(total > 1.5), "under_1.5": chance(total < 1.5),
        "over_2.5": chance(total > 2.5), "under_2.5": chance(total < 2.5),
        "btts_yes": chance((home_goals > 0) & (away_goals > 0)),
        "btts_no": chance((home_goals == 0) | (away_goals == 0)),
        "home_over_0.5": chance(home_goals > 0), "away_over_0.5": chance(away_goals > 0),
    }
    for line in HANDICAP_LINES:
        markets[f"home_ah_{line:+.1f}"] = chance(home_goals + line > away_goals)
        markets[f"away_ah_{line:+.1f}"] = chance(away_goals + line > home_goals)
    return markets


def market_mask(key: str, shape: tuple[int, ...]) -> np.ndarray | None:
    """Which cells of a score grid win the full-match market ``key``; None if it isn't one.

    Lets several picks in one match be priced together: AND their masks, then sum the grid.
    """
    home = np.arange(shape[0])[:, None]
    away = np.arange(shape[1])[None, :]
    total = home + away
    simple = {
        "home": home > away, "draw": home == away, "away": home < away,
        "1X": home >= away, "X2": home <= away, "12": home != away,
        "over_1.5": total > 1.5, "under_1.5": total < 1.5,
        "over_2.5": total > 2.5, "under_2.5": total < 2.5,
        "btts_yes": (home > 0) & (away > 0), "btts_no": (home == 0) | (away == 0),
        "home_over_0.5": home > 0, "away_over_0.5": away > 0,
    }
    mask = simple.get(key)
    if mask is None:
        for line in HANDICAP_LINES:
            if key == f"home_ah_{line:+.1f}":
                mask = home + line > away
            elif key == f"away_ah_{line:+.1f}":
                mask = away + line > home
    if mask is None and key.startswith("score_"):
        h, _, a = key.removeprefix("score_").partition("-")
        if h.isdigit() and a.isdigit() and int(h) < shape[0] and int(a) < shape[1]:
            mask = (home == int(h)) & (away == int(a))
    return None if mask is None else np.broadcast_to(mask, shape)


def top_scores(grid: np.ndarray, n: int = 3) -> list[tuple[int, int, float]]:
    """The ``n`` most likely exact scores as (home goals, away goals, chance), likeliest first.

    The grid's last row and column mean "that many or more", so they are not exact scores.
    """
    exact = grid[:-1, :-1]
    order = np.argsort(exact, axis=None)[::-1][:n]
    return [(int(i), int(j), float(exact[i, j]))
            for i, j in zip(*np.unravel_index(order, exact.shape))]


def half_markets(params: GoalsParams, home_team: str, away_team: str,
                 first_half_share: float) -> dict[str, float]:
    """Half-time result, goals in each half, "any half" over each line, and which half has more.

    The owner's main half market is ``either_half_over_2.5`` (Yes) / ``no_half_over_2.5`` (No):
    3 or more goals in the first half or in the second half.
    """
    lam, mu = expected_goals(params, home_team, away_team)
    first, second = first_half_share, 1 - first_half_share
    goals = np.arange(_HALF_TOTAL_CAP + 1)

    # half-time result: the first half on its own grid
    h1 = np.outer(_pmf_with_tail(lam * first), _pmf_with_tail(mu * first))
    home_goals, away_goals = goals[:, None], goals[None, :]
    markets = {
        "ht_home": float(h1[home_goals > away_goals].sum() / h1.sum()),
        "ht_draw": float(np.trace(h1) / h1.sum()),
        "ht_away": float(h1[home_goals < away_goals].sum() / h1.sum()),
    }

    # goals in each half: the sum of two independent Poissons is Poisson
    total_1, total_2 = (lam + mu) * first, (lam + mu) * second
    for line in HALF_LINES:
        k = int(np.floor(line))
        markets[f"h1_over_{line}"] = float(poisson.sf(k, total_1))
        markets[f"h1_under_{line}"] = float(poisson.cdf(k, total_1))
        markets[f"h2_over_{line}"] = float(poisson.sf(k, total_2))
        markets[f"h2_under_{line}"] = float(poisson.cdf(k, total_2))
        # "any half": Yes if the first or the second half goes over the line
        neither = float(poisson.cdf(k, total_1) * poisson.cdf(k, total_2))
        markets[f"either_half_over_{line}"] = 1 - neither
        markets[f"no_half_over_{line}"] = neither

    # single team: that team's own goals in each half, and "3+ in any half" style Yes/No
    for team, rate in (("home", lam), ("away", mu)):
        for line in HALF_LINES:
            k = int(np.floor(line))
            markets[f"{team}_h1_over_{line}"] = float(poisson.sf(k, rate * first))
            markets[f"{team}_h2_over_{line}"] = float(poisson.sf(k, rate * second))
            neither = float(poisson.cdf(k, rate * first) * poisson.cdf(k, rate * second))
            markets[f"{team}_any_half_over_{line}"] = 1 - neither
            markets[f"{team}_no_half_over_{line}"] = neither

    p1, p2 = _pmf_with_tail(total_1), _pmf_with_tail(total_2)
    both = np.outer(p1, p2)
    markets["h1_more_goals"] = float(both[home_goals > away_goals].sum())
    markets["h2_more_goals"] = float(both[home_goals < away_goals].sum())
    markets["halves_equal"] = float(np.trace(both))
    return markets
