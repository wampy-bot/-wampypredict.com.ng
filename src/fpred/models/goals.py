"""Dixon-Coles goals model: team attack and defence strengths -> a grid of exact-score chances.

Home expected goals = exp(attack[home] + defence[away] + home advantage); away expected goals =
exp(attack[away] + defence[home]). A higher ``defence`` means a team concedes more. Low scores
(0-0, 1-0, 0-1, 1-1) get the Dixon-Coles correction ``rho``. Recent matches weigh more:
weight = exp(-xi * days before the cut-off date). Only matches strictly before the cut-off
date are used (point-in-time rule).

A Gaussian prior holds strengths back towards a sensible centre, so a team with very few
matches can't get an absurd rating: established teams are pulled towards the league average,
and teams with fewer than ``MIN_MATCHES`` matches (usually newly promoted) towards the average
of the three weakest established teams. Such teams are flagged as "little data" (not known).
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import gammaln
from scipy.stats import poisson

log = logging.getLogger(__name__)

TRAINING_COLUMNS = ["match_date", "home_team", "away_team", "home_goals", "away_goals"]
DEFAULT_FIRST_HALF_SHARE = 0.45
MODEL_VERSION = "dixon-coles-prior-v2"  # change whenever the model changes
PRIOR_STRENGTH = 1.0   # default only; `fpred tune` chooses the value used for predictions
MIN_MATCHES = 10       # fewer matches in the window than this = "little data"
RHO_BOUNDS = (-0.2, 0.2)
_TAU_FLOOR = 1e-10


def _weakest_three(attack: dict[str, float], defence: dict[str, float],
                   pool: list[str]) -> tuple[float, float]:
    weakest = sorted(pool, key=lambda t: attack[t] - defence[t])[:3]
    return (float(np.mean([attack[t] for t in weakest])),
            float(np.mean([defence[t] for t in weakest])))


@dataclass(frozen=True)
class GoalsParams:
    attack: dict[str, float]
    defence: dict[str, float]
    home: float
    rho: float
    as_of: date
    matches: dict[str, int] = field(default_factory=dict)
    promoted: tuple[float, float] | None = None

    def rating(self, team: str) -> tuple[float, float, bool]:
        """(attack, defence, known). ``known`` is False for little-data and unseen teams.

        An unseen team gets the promoted-team centre (the 3 weakest established teams).
        """
        if team in self.attack:
            known = self.matches.get(team, MIN_MATCHES) >= MIN_MATCHES
            return self.attack[team], self.defence[team], known
        if self.promoted is not None:
            return self.promoted[0], self.promoted[1], False
        return (*_weakest_three(self.attack, self.defence, list(self.attack)), False)


def training_matches(conn: sqlite3.Connection, competition: str, as_of: date,
                     window_days: int = 1095) -> pd.DataFrame:
    """Results in ``competition`` from ``window_days`` before ``as_of`` up to (not including) it."""
    start = (as_of - timedelta(days=window_days)).isoformat()
    return pd.read_sql_query(
        "SELECT m.match_date, h.name AS home_team, a.name AS away_team, m.home_goals, m.away_goals "
        "FROM matches m JOIN teams h ON h.team_id = m.home_team_id "
        "JOIN teams a ON a.team_id = m.away_team_id "
        "WHERE m.competition = ? AND m.match_date >= ? AND m.match_date < ? "
        "ORDER BY m.match_date, m.match_id",
        conn, params=[competition, start, as_of.isoformat()],
    )


def first_half_share(conn: sqlite3.Connection, competition: str, as_of: date,
                     window_days: int = 1095) -> float:
    """Share of goals scored before half-time, over the same window as ``training_matches``."""
    start = (as_of - timedelta(days=window_days)).isoformat()
    first, total = conn.execute(
        "SELECT SUM(ht_home_goals + ht_away_goals), SUM(home_goals + away_goals) FROM matches "
        "WHERE competition = ? AND match_date >= ? AND match_date < ? "
        "AND ht_home_goals IS NOT NULL AND ht_away_goals IS NOT NULL",
        (competition, start, as_of.isoformat()),
    ).fetchone()
    if not total:
        return DEFAULT_FIRST_HALF_SHARE
    return float(first) / float(total)


def _tau(x: np.ndarray, y: np.ndarray, lam: np.ndarray, mu: np.ndarray, rho: float):
    """Dixon-Coles factor and its derivatives w.r.t. log lam, log mu and rho."""
    tau = np.ones_like(lam)
    d_ll, d_lm, d_rho = np.zeros_like(lam), np.zeros_like(lam), np.zeros_like(lam)
    c00, c01, c10, c11 = (x == 0) & (y == 0), (x == 0) & (y == 1), (x == 1) & (y == 0), (x == 1) & (y == 1)
    lm = lam * mu
    tau[c00] = 1 - lm[c00] * rho
    d_ll[c00] = d_lm[c00] = -lm[c00] * rho
    d_rho[c00] = -lm[c00]
    tau[c01] = 1 + lam[c01] * rho
    d_ll[c01] = lam[c01] * rho
    d_rho[c01] = lam[c01]
    tau[c10] = 1 + mu[c10] * rho
    d_lm[c10] = mu[c10] * rho
    d_rho[c10] = mu[c10]
    tau[c11] = 1 - rho
    d_rho[c11] = -1.0
    clipped = tau < _TAU_FLOOR
    tau[clipped] = _TAU_FLOOR
    d_ll[clipped] = d_lm[clipped] = d_rho[clipped] = 0.0
    return tau, d_ll, d_lm, d_rho


def fit_goals(matches: pd.DataFrame, as_of: date, xi: float = 0.0019,
              prior_strength: float = PRIOR_STRENGTH) -> GoalsParams:
    """Fit team strengths on matches strictly before ``as_of``."""
    dates = pd.to_datetime(matches["match_date"])
    df = matches[dates < pd.Timestamp(as_of)]
    if df.empty:
        raise ValueError(f"no matches before {as_of} to fit the goals model on")
    teams = sorted(set(df["home_team"]) | set(df["away_team"]))
    n = len(teams)
    index = {t: i for i, t in enumerate(teams)}
    h = df["home_team"].map(index).to_numpy()
    a = df["away_team"].map(index).to_numpy()
    x = df["home_goals"].to_numpy(dtype=float)
    y = df["away_goals"].to_numpy(dtype=float)
    days = (pd.Timestamp(as_of) - pd.to_datetime(df["match_date"])).dt.days.to_numpy(dtype=float)
    w = np.exp(-xi * days)
    const = gammaln(x + 1) + gammaln(y + 1)
    counts = pd.concat([df["home_team"], df["away_team"]]).value_counts()
    matches_played = {t: int(counts[t]) for t in teams}
    established = [t for t in teams if matches_played[t] >= MIN_MATCHES]
    little_data = np.array([matches_played[t] < MIN_MATCHES for t in teams])

    def unpack(theta: np.ndarray):
        attack = np.append(theta[: n - 1], -theta[: n - 1].sum())  # mean attack held at 0
        return attack, theta[n - 1 : 2 * n - 1], theta[2 * n - 1], theta[2 * n]

    def solve(attack_centre: np.ndarray, defence_offset: np.ndarray, start: np.ndarray):
        """Maximise the weighted likelihood with a Gaussian prior on every team's strengths.

        Prior: attack around ``attack_centre``; defence around the mean defence plus
        ``defence_offset`` (so the league's scoring level is not pulled down).
        """
        def objective(theta: np.ndarray) -> tuple[float, np.ndarray]:
            attack, defence, home, rho = unpack(theta)
            log_lam = attack[h] + defence[a] + home
            log_mu = attack[a] + defence[h]
            lam, mu = np.exp(log_lam), np.exp(log_mu)
            tau, d_ll, d_lm, d_rho = _tau(x, y, lam, mu, rho)
            loglik = x * log_lam - lam + y * log_mu - mu - const + np.log(tau)
            off_attack = attack - attack_centre
            off_defence = defence - defence.mean() - defence_offset
            value = -np.sum(w * loglik) + prior_strength * (
                np.sum(off_attack**2) + np.sum(off_defence**2))
            g_lam = -w * (x - lam + d_ll / tau)          # d value / d log_lam, per match
            g_mu = -w * (y - mu + d_lm / tau)            # d value / d log_mu, per match
            g_attack = (np.bincount(h, g_lam, n) + np.bincount(a, g_mu, n)
                        + 2 * prior_strength * off_attack)
            g_defence = (np.bincount(a, g_lam, n) + np.bincount(h, g_mu, n)
                         + 2 * prior_strength * (off_defence - off_defence.mean()))
            grad = np.concatenate([
                g_attack[: n - 1] - g_attack[n - 1],
                g_defence,
                [g_lam.sum(), -np.sum(w * d_rho / tau)],
            ])
            return float(value), grad

        bounds = [(None, None)] * (2 * n) + [RHO_BOUNDS]
        result = minimize(objective, start, jac=True, method="L-BFGS-B", bounds=bounds)
        if not result.success:
            log.warning("goals model fit for %s did not fully converge: %s", as_of, result.message)
        return result.x

    # Pass 1: every team pulled towards the league average.
    theta = solve(np.zeros(n), np.zeros(n), np.zeros(2 * n + 1))
    pool = established if len(established) >= 3 else teams

    # Pass 2: little-data teams pulled towards the promoted-team centre instead.
    if little_data.any():
        attack, defence, _, _ = unpack(theta)
        fitted_a = dict(zip(teams, attack))
        fitted_d = dict(zip(teams, defence))
        centre_a, centre_d = _weakest_three(fitted_a, fitted_d, pool)
        theta = solve(np.where(little_data, centre_a, 0.0),
                      np.where(little_data, centre_d - defence.mean(), 0.0), theta)

    attack, defence, home, rho = unpack(theta)
    attack_by_team = {t: float(v) for t, v in zip(teams, attack)}
    defence_by_team = {t: float(v) for t, v in zip(teams, defence)}
    log.info("fitted goals model as of %s on %d matches (%d teams, %d with little data)",
             as_of, len(df), n, int(little_data.sum()))
    return GoalsParams(
        attack=attack_by_team,
        defence=defence_by_team,
        home=float(home),
        rho=float(rho),
        as_of=as_of,
        matches=matches_played,
        promoted=_weakest_three(attack_by_team, defence_by_team, pool),
    )


def expected_goals(params: GoalsParams, home_team: str, away_team: str) -> tuple[float, float]:
    """(home expected goals, away expected goals) for one match."""
    home_attack, home_defence, _ = params.rating(home_team)
    away_attack, away_defence, _ = params.rating(away_team)
    lam = float(np.exp(home_attack + away_defence + params.home))
    mu = float(np.exp(away_attack + home_defence))
    return lam, mu


def score_grid(params: GoalsParams, home_team: str, away_team: str,
               max_goals: int = 10) -> np.ndarray:
    """Chance of each score; rows are home goals, columns away goals.

    The last row and column mean "``max_goals`` or more", so no probability is lost.
    """
    lam, mu = expected_goals(params, home_team, away_team)
    goals = np.arange(max_goals + 1)
    p_home, p_away = poisson.pmf(goals, lam), poisson.pmf(goals, mu)
    p_home[-1], p_away[-1] = poisson.sf(max_goals - 1, lam), poisson.sf(max_goals - 1, mu)
    grid = np.outer(p_home, p_away)
    rho = params.rho
    for (i, j), tau in {(0, 0): 1 - lam * mu * rho, (0, 1): 1 + lam * rho,
                        (1, 0): 1 + mu * rho, (1, 1): 1 - rho}.items():
        grid[i, j] *= max(tau, _TAU_FLOOR)
    return grid / grid.sum()
