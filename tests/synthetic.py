"""A simulated league with known team strengths, for testing the goals model."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from fpred.sources.base import CANONICAL_MATCH_COLUMNS, INT_COLUMNS


def _round_robin(names: list[str]) -> list[list[tuple[str, str]]]:
    """Circle method: every team meets every other team once, in len(names) - 1 rounds."""
    teams = list(names)
    rounds = []
    for r in range(len(teams) - 1):
        pairs = [(teams[i], teams[-1 - i]) for i in range(len(teams) // 2)]
        rounds.append([(b, a) if (r + i) % 2 else (a, b) for i, (a, b) in enumerate(pairs)])
        teams = [teams[0], teams[-1], *teams[1:-1]]
    return rounds


def simulate_league(
    seasons: int, start_year: int = 2020, teams: int = 20, home: float = 0.25, seed: int = 7
) -> tuple[pd.DataFrame, dict[str, float], dict[str, float]]:
    """Double round-robin seasons on Saturdays; goals are Poisson with known strengths (rho = 0)."""
    rng = np.random.default_rng(seed)
    names = [f"T{i:02d}" for i in range(teams)]
    attack = dict(zip(names, np.linspace(-0.4, 0.4, teams).tolist()))
    defence = dict(zip(names, np.linspace(0.3, -0.3, teams).tolist()))
    rows = []
    for s in range(seasons):
        year = start_year + s
        first = date(year, 8, 10)
        first += timedelta(days=(5 - first.weekday()) % 7)  # first Saturday on/after 10 August
        half = _round_robin(names)
        fixtures = half + [[(a, h) for h, a in rnd] for rnd in half]
        for k, rnd in enumerate(fixtures):
            day = (first + timedelta(days=7 * k)).isoformat()
            for h, a in rnd:
                lam = np.exp(attack[h] + defence[a] + home)
                mu = np.exp(attack[a] + defence[h])
                rows.append({
                    "competition": "E0", "season": f"{year}-{(year + 1) % 100:02d}",
                    "match_date": day, "kickoff_utc": None, "home_team": h, "away_team": a,
                    "home_goals": int(rng.poisson(lam)), "away_goals": int(rng.poisson(mu)),
                })
    df = pd.DataFrame(rows)
    # half-time scores: each goal falls in the first half with chance 0.45 (own random stream,
    # so adding them doesn't change any full-time score)
    half = np.random.default_rng(seed + 1000)
    df["ht_home_goals"] = half.binomial(df["home_goals"].to_numpy(), 0.45)
    df["ht_away_goals"] = half.binomial(df["away_goals"].to_numpy(), 0.45)
    for column in CANONICAL_MATCH_COLUMNS:
        if column not in df:
            df[column] = None
    df = df[list(CANONICAL_MATCH_COLUMNS)]
    for column in INT_COLUMNS:
        df[column] = df[column].astype("Int64")
    df[["home_xg", "away_xg"]] = df[["home_xg", "away_xg"]].astype(float)
    return df, attack, defence
