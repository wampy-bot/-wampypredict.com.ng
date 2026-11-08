"""The plug-in point for data sources.

Every source returns the same canonical match table, so nothing downstream needs to know
where a row came from. Adding a provider later means writing one adapter that satisfies
``DataSource``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import pandas as pd

CANONICAL_MATCH_COLUMNS: tuple[str, ...] = (
    "competition",
    "season",
    "match_date",
    "kickoff_utc",
    "home_team",
    "away_team",
    "home_goals",
    "away_goals",
    "ht_home_goals",
    "ht_away_goals",
    "home_shots",
    "away_shots",
    "home_sot",
    "away_sot",
    "home_fouls",
    "away_fouls",
    "home_corners",
    "away_corners",
    "home_yellows",
    "away_yellows",
    "home_reds",
    "away_reds",
    "referee",
    "home_xg",
    "away_xg",
)

INT_COLUMNS: tuple[str, ...] = CANONICAL_MATCH_COLUMNS[
    CANONICAL_MATCH_COLUMNS.index("home_goals") : CANONICAL_MATCH_COLUMNS.index("away_reds") + 1
]


ODDS_COLUMNS: tuple[str, ...] = (
    "competition",
    "season",
    "match_date",
    "home_team",
    "away_team",
    "bookmaker",
    "market",
    "selection",
    "is_closing",
    "price",
)


@dataclass(frozen=True)
class SourceCapabilities:
    """What a source can provide."""

    name: str
    competitions: tuple[str, ...]
    stats: tuple[str, ...]
    needs_key: bool


class SourceError(Exception):
    """A source could not deliver data (network, HTTP or format problem)."""


@runtime_checkable
class DataSource(Protocol):
    """Anything that can return the canonical match table for one competition and season."""

    capabilities: SourceCapabilities

    def fetch_matches(self, competition: str, season_start: int) -> pd.DataFrame: ...


@runtime_checkable
class OddsSource(Protocol):
    """A source that can also return bookmaker odds (``ODDS_COLUMNS``) for a season."""

    def fetch_odds(self, competition: str, season_start: int) -> pd.DataFrame: ...
