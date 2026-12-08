"""Stored results shown as plain facts (spec 10.6): two teams side by side, and league trends.

Nothing here is a prediction. Everything is counted from matches before ``today`` only.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from fpred.leagues import ALL_LEAGUES
from fpred.models.counts import stat_matches
from fpred.predict import FORM_GAMES, HeadToHead, head_to_head, last_results

LAST_GAMES = 20
COUNT_FACTS: dict[str, str] = {"corners": "Corners", "cards": "Cards", "shots": "Shots",
                               "sot": "Shots on target", "fouls": "Fouls"}


@dataclass(frozen=True)
class TeamFacts:
    team: str
    games: int                 # league matches counted (the last 20 at most)
    form: list[str]            # last 5 results, newest first
    wins: int
    draws: int
    losses: int
    scored: float              # per game
    conceded: float
    counts: dict[str, float]   # title -> per game by this team; missing where not recorded


@dataclass(frozen=True)
class Comparison:
    a: TeamFacts
    b: TeamFacts
    h2h: HeadToHead


@dataclass(frozen=True)
class LeagueTrend:
    competition: str
    name: str
    season: str
    games: int
    home_wins: float           # shares of the season's matches
    draws: float
    away_wins: float
    goals: float               # per game
    over25: float
    btts: float
    corners: float | None      # per game, both teams
    cards: float | None


def _before(conn: sqlite3.Connection, competition: str, today: date) -> pd.DataFrame:
    matches = stat_matches(conn, competition)
    return matches[matches["match_date"] < today.isoformat()]


def league_teams(conn: sqlite3.Connection, competition: str, today: date) -> list[str]:
    """Teams with a league match in the year before ``today``, by name."""
    matches = _before(conn, competition, today)
    recent = matches[matches["match_date"] >= (today - timedelta(days=365)).isoformat()]
    return sorted(set(recent["home_team"]) | set(recent["away_team"]))


def _team_facts(matches: pd.DataFrame, team: str) -> TeamFacts:
    played = matches[(matches["home_team"] == team) | (matches["away_team"] == team)]
    played = played.tail(LAST_GAMES)
    at_home = played["home_team"] == team
    own = played["home_goals"].where(at_home, played["away_goals"]).astype(float)
    other = played["away_goals"].where(at_home, played["home_goals"]).astype(float)
    counts = {}
    for stat, title in COUNT_FACTS.items():
        if f"home_{stat}" not in played:
            continue
        made = pd.to_numeric(played[f"home_{stat}"].where(at_home, played[f"away_{stat}"]),
                             errors="coerce").dropna()
        if len(made):
            counts[title] = float(made.mean())
    return TeamFacts(team, len(played), last_results(matches, team, FORM_GAMES),
                     int((own > other).sum()), int((own == other).sum()),
                     int((own < other).sum()), float(own.mean()), float(other.mean()), counts)


def compare_teams(conn: sqlite3.Connection, competition: str, a: str, b: str,
                  today: date) -> Comparison | None:
    """Both teams' last league matches and their meetings; None unless both have played."""
    matches = _before(conn, competition, today)
    known = set(matches["home_team"]) | set(matches["away_team"])
    if a == b or a not in known or b not in known:
        return None
    return Comparison(_team_facts(matches, a), _team_facts(matches, b),
                      head_to_head(conn, a, b, today))


def league_trends(conn: sqlite3.Connection, competitions: Iterable[str],
                  today: date) -> list[LeagueTrend]:
    """Each league's newest season so far. Leagues with no match before ``today`` are left out."""
    trends = []
    for code in competitions:
        matches = _before(conn, code, today)
        if matches.empty:
            continue
        season = matches["season"].iloc[-1]
        this = matches[matches["season"] == season]
        home, away = this["home_goals"].astype(float), this["away_goals"].astype(float)

        def per_game(stat: str) -> float | None:
            if f"home_{stat}" not in this:
                return None
            total = (pd.to_numeric(this[f"home_{stat}"], errors="coerce")
                     + pd.to_numeric(this[f"away_{stat}"], errors="coerce")).dropna()
            return float(total.mean()) if len(total) else None

        trends.append(LeagueTrend(
            code, ALL_LEAGUES.get(code, code), season, len(this),
            float((home > away).mean()), float((home == away).mean()),
            float((home < away).mean()), float((home + away).mean()),
            float((home + away > 2.5).mean()), float(((home > 0) & (away > 0)).mean()),
            per_game("corners"), per_game("cards")))
    return trends
