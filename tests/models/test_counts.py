from datetime import date

import numpy as np
import pandas as pd
import pytest

from fpred.models.counts import (
    MIN_COUNT_MATCHES,
    STATS,
    CountDist,
    fit_counts,
    ladder,
    with_stat_columns,
)


def league(seed: int = 3, rounds: int = 12) -> pd.DataFrame:
    """Six teams; team A wins many corners, team F concedes many."""
    rng = np.random.default_rng(seed)
    teams = list("ABCDEF")
    wins = dict(zip(teams, (8.0, 5.0, 5.0, 5.0, 5.0, 5.0)))
    gives = dict(zip(teams, (1.0, 1.0, 1.0, 1.0, 1.0, 1.6)))
    rows = []
    for r in range(rounds):
        for h in teams:
            for a in teams:
                if h != a:
                    rows.append({"match_date": f"2025-{1 + r % 12:02d}-{1 + (r * 7) % 28:02d}",
                                 "home_team": h, "away_team": a,
                                 "home_corners": rng.poisson(wins[h] * gives[a] * 1.1),
                                 "away_corners": rng.poisson(wins[a] * gives[h] * 0.9)})
    return pd.DataFrame(rows)


def test_a_team_that_wins_many_corners_raises_the_expected_total() -> None:
    model = fit_counts(league(), "corners", shrink=5)
    assert model.dist("A", "B").mean > model.dist("C", "B").mean + 1.5
    assert model.dist("B", "F").mean > model.dist("B", "C").mean + 1


def test_home_side_expects_more_than_the_same_team_away() -> None:
    model = fit_counts(league(), "corners", shrink=5)
    home, _ = model.expected("B", "C")
    _, away = model.expected("C", "B")
    assert home > away


def test_an_unseen_team_gets_the_league_average() -> None:
    model = fit_counts(league(), "corners", shrink=5)
    assert model.dist("New", "Other").mean == pytest.approx(model.home_mean + model.away_mean)


def test_more_shrink_pulls_a_team_towards_the_average() -> None:
    data = league()
    average = fit_counts(data, "corners", 5).dist("New", "Other").mean
    light = fit_counts(data, "corners", 1).dist("A", "B").mean
    heavy = fit_counts(data, "corners", 500).dist("A", "B").mean
    assert abs(heavy - average) < abs(light - average)


def test_too_few_matches_with_the_stat_means_no_model() -> None:
    few = league().head(MIN_COUNT_MATCHES - 1)
    assert fit_counts(few, "corners") is None
    blank = league().assign(home_corners=None)
    assert fit_counts(blank, "corners") is None


def test_over_and_under_a_line_add_up_and_are_never_certain() -> None:
    dist = fit_counts(league(), "corners").dist("A", "B")
    for line in (0.5, 8.5, 14.5, 60.5):
        assert dist.over(line) + dist.under(line) == pytest.approx(1)
        assert 0 <= dist.over(line) <= 1
    assert dist.over(8.5) > dist.over(12.5)
    assert sum(dist.pmf(k) for k in range(200)) == pytest.approx(1, abs=1e-6)


def test_spread_wider_than_poisson_is_kept() -> None:
    wide = CountDist(mean=10.0, size=5.0)
    plain = CountDist(mean=10.0, size=None)
    assert wide.over(15.5) > plain.over(15.5)


def test_ladder_picks_the_lines_nearest_60_75_and_80() -> None:
    dist = CountDist(mean=10.3, size=None)
    rungs = ladder(dist, "over")
    assert [target for target, _, _ in rungs] == sorted({t for t, _, _ in rungs})
    assert rungs
    for target, line, chance in rungs:
        assert chance == pytest.approx(dist.over(line))
        assert abs(chance - target) <= 0.10
        # no neighbouring line is closer to the target
        for other in (line - 1, line + 1):
            if other > 0:
                assert abs(dist.over(other) - target) >= abs(chance - target) - 1e-12
    lines = [line for _, line, _ in rungs]
    assert len(lines) == len(set(lines))          # one line is never shown twice
    under = ladder(dist, "under")
    assert all(chance == pytest.approx(dist.under(line)) for _, line, chance in under)
    assert min(line for _, line, _ in under) > max(lines)


def test_ladder_is_empty_when_no_line_is_near_a_rung() -> None:
    assert ladder(CountDist(mean=0.12, size=None), "over") == []   # e.g. red cards: 11%


def test_saves_and_cards_are_built_from_the_stored_columns() -> None:
    raw = pd.DataFrame({"home_sot": [5, 2], "away_sot": [3, 4], "home_goals": [2, 3],
                        "away_goals": [1, 0], "home_yellows": [2, 1], "away_yellows": [3, 0],
                        "home_reds": [0, 1], "away_reds": [1, 0]})
    out = with_stat_columns(raw)
    assert out["home_saves"].tolist() == [2, 4]       # away shots on target minus away goals
    assert out["away_saves"].tolist() == [3, 0]       # never below zero (own goals blur it)
    assert out["home_cards"].tolist() == [2, 2]       # a red counts as one card
    assert out["away_cards"].tolist() == [4, 0]
    assert set(STATS) == {"corners", "cards", "shots", "sot", "saves", "fouls", "reds"}


def test_fit_uses_only_rows_it_is_given() -> None:
    data = league()
    cut = date(2025, 7, 1).isoformat()
    early = data[data["match_date"] < cut]
    assert fit_counts(early, "corners").matches == len(early)
