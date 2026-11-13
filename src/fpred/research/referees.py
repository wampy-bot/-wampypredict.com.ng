"""Referee numbers (spec 10.7, step 8a part 4).

Only the Premier League (E0) and Championship (E1) files name the referee, so only English
matches count. Cards and fouls are both teams together, per game.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

import pandas as pd

REFEREE_LEAGUES: tuple[str, ...] = ("E0", "E1")


@dataclass(frozen=True)
class RefereeStats:
    name: str
    competitions: tuple[str, ...]
    games: int
    yellows: float | None      # both teams, per game
    reds: float | None
    fouls: float | None
    home_wins: float           # share of games


def _per_game(frame: pd.DataFrame, stat: str) -> float | None:
    if f"home_{stat}" not in frame:
        return None
    total = (pd.to_numeric(frame[f"home_{stat}"], errors="coerce")
             + pd.to_numeric(frame[f"away_{stat}"], errors="coerce")).dropna()
    return float(total.mean()) if len(total) else None


def summarise(name: str, games: pd.DataFrame) -> RefereeStats:
    return RefereeStats(
        name, tuple(sorted(set(games["competition"]))), len(games),
        _per_game(games, "yellows"), _per_game(games, "reds"), _per_game(games, "fouls"),
        float((games["home_goals"] > games["away_goals"]).mean()) if len(games) else 0.0)


def english(matches: pd.DataFrame, competitions: Collection[str] = REFEREE_LEAGUES,
            seasons: Collection[str] | None = None) -> pd.DataFrame:
    if matches.empty:
        return matches
    wanted = matches["competition"].isin([c for c in competitions if c in REFEREE_LEAGUES])
    if seasons is not None:
        wanted &= matches["season"].isin(list(seasons))
    return matches[wanted]


def referee_table(matches: pd.DataFrame, competitions: Collection[str] = REFEREE_LEAGUES,
                  seasons: Collection[str] | None = None) -> list[RefereeStats]:
    """Every named referee in these English leagues (and seasons), busiest first."""
    games = english(matches, competitions, seasons)
    if games.empty:
        return []
    games = games[games["referee"].notna() & (games["referee"].astype(str).str.strip() != "")]
    out = [summarise(str(name), mine) for name, mine in games.groupby("referee", sort=True)]
    out.sort(key=lambda r: (-r.games, r.name))
    return out
