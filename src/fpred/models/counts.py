"""Count markets: corners, cards, shots, shots on target, saves, fouls and red cards.

For one statistic, a team's matches say how much it produces and how much it allows compared
with the league average at the same venue. Both ratios are held back towards 1 by ``shrink``
pretend average matches, so a few odd games can't swing them. The expected match total is

    home average x home team's "for" x away team's "against"
  + away average x away team's "for" x home team's "against"

and the total follows a negative binomial around it (spread measured on the same matches), or a
Poisson when the matches show no extra spread. Only the rows passed in are used, so the caller
keeps the point-in-time rule by passing matches from before the cut-off date.

Not built: a referee adjustment. Six of the eight leagues have no referee names in the free
files and the fixture list rarely names the referee before kickoff.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd
from scipy.stats import nbinom, poisson

# stat -> (page title, what one unit is called)
STATS: dict[str, tuple[str, str]] = {
    "corners": ("Corners", "corners"),
    "cards": ("Cards", "cards"),
    "shots": ("Shots", "shots"),
    "sot": ("Shots on target", "shots on target"),
    "saves": ("Goalkeeper saves", "saves"),
    "fouls": ("Fouls", "fouls"),
    "reds": ("Red cards", "red cards"),
}
STAT_SOURCE_COLUMNS: tuple[str, ...] = (
    "home_goals", "away_goals", "home_shots", "away_shots", "home_sot", "away_sot",
    "home_fouls", "away_fouls", "home_corners", "away_corners", "home_yellows", "away_yellows",
    "home_reds", "away_reds")
MIN_COUNT_MATCHES = 150       # same floor as the goals model
DEFAULT_SHRINK = 10.0
SHRINK_GRID: tuple[float, ...] = (5.0, 10.0, 20.0, 40.0, 80.0, 160.0)
LADDER_TARGETS: tuple[float, ...] = (0.60, 0.75, 0.80)
LADDER_TOLERANCE = 0.10       # a rung is shown only if some line's chance is this close to it
_MAX_LINE = 80
_FIT_ROUNDS = 25


def with_stat_columns(matches: pd.DataFrame) -> pd.DataFrame:
    """A copy with the derived per-team columns: cards (yellows + reds, a red counts as one
    card) and saves (shots on target faced minus goals conceded, never below zero)."""
    out = matches.copy()
    if {"home_yellows", "away_yellows", "home_reds", "away_reds"} <= set(out.columns):
        for side in ("home", "away"):
            out[f"{side}_cards"] = (pd.to_numeric(out[f"{side}_yellows"], errors="coerce")
                                    + pd.to_numeric(out[f"{side}_reds"], errors="coerce"))
    if {"home_sot", "away_sot", "home_goals", "away_goals"} <= set(out.columns):
        for side, other in (("home", "away"), ("away", "home")):
            out[f"{side}_saves"] = (pd.to_numeric(out[f"{other}_sot"], errors="coerce")
                                    - pd.to_numeric(out[f"{other}_goals"], errors="coerce")
                                    ).clip(lower=0)
    return out


@dataclass(frozen=True)
class CountDist:
    """How a match total is spread. ``size=None`` means Poisson (no extra spread)."""

    mean: float
    size: float | None

    def _frozen(self):
        if self.size is None:
            return poisson(self.mean)
        return nbinom(self.size, self.size / (self.size + self.mean))

    def pmf(self, k: int) -> float:
        return float(self._frozen().pmf(k))

    def over(self, line: float) -> float:
        return float(self._frozen().sf(math.floor(line)))

    def under(self, line: float) -> float:
        return float(self._frozen().cdf(math.floor(line)))


@dataclass(frozen=True)
class TeamCounts:
    games: int
    made: float       # per game, by this team
    allowed: float    # per game, by its opponents


@dataclass(frozen=True)
class CountModel:
    stat: str
    home_mean: float
    away_mean: float
    made: dict[str, float]       # team -> ratio to the league average (1 = average)
    allowed: dict[str, float]
    size: float | None
    matches: int
    teams: dict[str, TeamCounts] = field(default_factory=dict)

    def expected(self, home: str, away: str) -> tuple[float, float]:
        """(home team's expected count, away team's expected count)."""
        return (self.home_mean * self.made.get(home, 1.0) * self.allowed.get(away, 1.0),
                self.away_mean * self.made.get(away, 1.0) * self.allowed.get(home, 1.0))

    def dist(self, home: str, away: str) -> CountDist:
        return CountDist(sum(self.expected(home, away)), self.size)


def fit_counts(matches: pd.DataFrame, stat: str,
               shrink: float = DEFAULT_SHRINK) -> CountModel | None:
    """Fit one statistic on ``matches``; None when fewer than ``MIN_COUNT_MATCHES`` rows have it."""
    home_col, away_col = f"home_{stat}", f"away_{stat}"
    if not {home_col, away_col, "home_team", "away_team"} <= set(matches.columns):
        return None
    df = pd.DataFrame({
        "home_team": matches["home_team"], "away_team": matches["away_team"],
        "h": pd.to_numeric(matches[home_col], errors="coerce"),
        "a": pd.to_numeric(matches[away_col], errors="coerce")}).dropna()
    if len(df) < MIN_COUNT_MATCHES:
        return None
    home_mean, away_mean = float(df["h"].mean()), float(df["a"].mean())
    if home_mean <= 0 or away_mean <= 0:
        return None
    names = sorted(set(df["home_team"]) | set(df["away_team"]))
    index = {t: i for i, t in enumerate(names)}
    n = len(names)
    hi, ai = df["home_team"].map(index).to_numpy(), df["away_team"].map(index).to_numpy()
    h, a = df["h"].to_numpy(dtype=float), df["a"].to_numpy(dtype=float)
    pad = shrink * (home_mean + away_mean) / 2
    made_sum = np.bincount(hi, h, n) + np.bincount(ai, a, n)
    allowed_sum = np.bincount(hi, a, n) + np.bincount(ai, h, n)
    games = np.bincount(hi, minlength=n) + np.bincount(ai, minlength=n)
    made_ratio, allowed_ratio = np.ones(n), np.ones(n)
    for _ in range(_FIT_ROUNDS):   # each ratio given the opponents' current ratios
        made_ratio = (made_sum + pad) / (
            np.bincount(hi, home_mean * allowed_ratio[ai], n)
            + np.bincount(ai, away_mean * allowed_ratio[hi], n) + pad)
        allowed_ratio = (allowed_sum + pad) / (
            np.bincount(hi, away_mean * made_ratio[ai], n)
            + np.bincount(ai, home_mean * made_ratio[hi], n) + pad)
    mu = (home_mean * made_ratio[hi] * allowed_ratio[ai]
          + away_mean * made_ratio[ai] * allowed_ratio[hi])
    total = h + a
    extra = float(np.mean((total - mu) ** 2) - np.mean(mu))
    size = float(np.mean(mu**2) / extra) if extra > 1e-9 else None
    made = dict(zip(names, made_ratio))
    allowed = dict(zip(names, allowed_ratio))
    games = dict(zip(names, games))
    made_sum, allowed_sum = dict(zip(names, made_sum)), dict(zip(names, allowed_sum))
    return CountModel(
        stat=stat, home_mean=home_mean, away_mean=away_mean,
        made={t: float(v) for t, v in made.items()},
        allowed={t: float(v) for t, v in allowed.items()},
        size=size, matches=len(df),
        teams={t: TeamCounts(int(games[t]), float(made_sum[t] / games[t]),
                             float(allowed_sum[t] / games[t])) for t in names if games[t] > 0})


def ladder(dist: CountDist, direction: str,
           targets: tuple[float, ...] = LADDER_TARGETS) -> list[tuple[float, float, float]]:
    """The confidence ladder: for each target chance, the half-line whose "over" (or "under")
    chance is nearest to it, as (target, line, chance), lowest target first.

    A rung with no line within ``LADDER_TOLERANCE`` is left out, and a line is shown once (on
    the rung it is nearest to).
    """
    chance_of = dist.over if direction == "over" else dist.under
    lines = [k + 0.5 for k in range(_MAX_LINE)]
    chances = [chance_of(line) for line in lines]
    best: dict[float, tuple[float, float, float]] = {}   # line -> (gap, target, chance)
    for target in targets:
        gap, line, chance = min((abs(c - target), line, c) for line, c in zip(lines, chances))
        if gap <= LADDER_TOLERANCE and (line not in best or gap < best[line][0]):
            best[line] = (gap, target, chance)
    return sorted((target, line, chance) for line, (_, target, chance) in best.items())


def stat_matches(conn: sqlite3.Connection, competition: str) -> pd.DataFrame:
    """Every stored match of ``competition`` with its count columns (derived ones included),
    oldest first. Callers cut it by date themselves."""
    columns = ", ".join(f"m.{c}" for c in STAT_SOURCE_COLUMNS)
    frame = pd.read_sql_query(
        "SELECT m.match_id, m.season, m.match_date, h.name AS home_team, a.name AS away_team, "
        f"{columns} FROM matches m JOIN teams h ON h.team_id = m.home_team_id "
        "JOIN teams a ON a.team_id = m.away_team_id WHERE m.competition = ? "
        "ORDER BY m.match_date, m.match_id", conn, params=[competition])
    return with_stat_columns(frame)


def window(matches: pd.DataFrame, as_of: date, window_days: int) -> pd.DataFrame:
    """Rows from ``window_days`` before ``as_of`` up to, not including, ``as_of``."""
    start = (as_of - timedelta(days=window_days)).isoformat()
    return matches[(matches["match_date"] >= start) & (matches["match_date"] < as_of.isoformat())]
