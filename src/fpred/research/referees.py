"""Referee numbers (spec 10.7, step 8a part 4).

Only the English (E0 to E3, EC) and Scottish (SC0 to SC3) files name the referee, so only those
matches count; the German, Italian, Spanish and French second divisions do not. Referees are kept
apart by country, so an English and a Scottish referee with the same initial and surname are
never mixed. Cards and fouls are both teams together, per game.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

import pandas as pd

REFEREE_COUNTRY: dict[str, str] = {
    "E0": "England", "E1": "England", "SC0": "Scotland",
    "E2": "England", "E3": "England", "EC": "England",
    "SC1": "Scotland", "SC2": "Scotland", "SC3": "Scotland",
}
REFEREE_LEAGUES: tuple[str, ...] = tuple(REFEREE_COUNTRY)


@dataclass(frozen=True)
class RefereeStats:
    name: str
    competitions: tuple[str, ...]
    games: int
    yellows: float | None      # both teams, per game
    reds: float | None
    fouls: float | None
    home_wins: float           # share of games
    country: str = ""


def _per_game(frame: pd.DataFrame, stat: str) -> float | None:
    if f"home_{stat}" not in frame:
        return None
    total = (pd.to_numeric(frame[f"home_{stat}"], errors="coerce")
             + pd.to_numeric(frame[f"away_{stat}"], errors="coerce")).dropna()
    return float(total.mean()) if len(total) else None


def summarise(name: str, games: pd.DataFrame, country: str = "") -> RefereeStats:
    return RefereeStats(
        name, tuple(sorted(set(games["competition"]))), len(games),
        _per_game(games, "yellows"), _per_game(games, "reds"), _per_game(games, "fouls"),
        float((games["home_goals"] > games["away_goals"]).mean()) if len(games) else 0.0,
        country)


def with_referees(matches: pd.DataFrame, competitions: Collection[str] = REFEREE_LEAGUES,
                  seasons: Collection[str] | None = None) -> pd.DataFrame:
    """The matches of these leagues whose files name the referee (and of these seasons)."""
    if matches.empty:
        return matches
    wanted = matches["competition"].isin([c for c in competitions if c in REFEREE_COUNTRY])
    if seasons is not None:
        wanted &= matches["season"].isin(list(seasons))
    return matches[wanted]


def referee_table(matches: pd.DataFrame, competitions: Collection[str] = REFEREE_LEAGUES,
                  seasons: Collection[str] | None = None) -> list[RefereeStats]:
    """Every named referee in these leagues (and seasons), busiest first, one line per
    referee per country."""
    games = with_referees(matches, competitions, seasons)
    if games.empty:
        return []
    games = games[games["referee"].notna() & (games["referee"].astype(str).str.strip() != "")]
    games = games.assign(country=games["competition"].map(REFEREE_COUNTRY))
    out = [summarise(str(name), mine, str(country))
           for (country, name), mine in games.groupby(["country", "referee"], sort=True)]
    out.sort(key=lambda r: (-r.games, r.name, r.country))
    return out
