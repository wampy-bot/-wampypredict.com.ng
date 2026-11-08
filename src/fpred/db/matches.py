"""Writing matches idempotently: one row per (competition, season, date, home, away)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from fpred.db.teams import resolve_team
from fpred.sources.base import CANONICAL_MATCH_COLUMNS

_KEY = ("competition", "season", "match_date", "home_team_id", "away_team_id")
_DATA = tuple(c for c in CANONICAL_MATCH_COLUMNS if c not in ("home_team", "away_team"))
_COLUMNS = (*_DATA[:3], "home_team_id", "away_team_id", *_DATA[3:], "source", "loaded_at_utc")
_UPSERT_SQL = (
    f"INSERT INTO matches ({', '.join(_COLUMNS)}) VALUES ({', '.join('?' * len(_COLUMNS))}) "
    f"ON CONFLICT ({', '.join(_KEY)}) DO UPDATE SET "
    + ", ".join(f"{c} = excluded.{c}" for c in _COLUMNS if c not in _KEY)
)


@dataclass(frozen=True)
class UpsertResult:
    inserted: int
    updated: int
    new_teams: tuple[str, ...] = ()


def _plain(value: Any) -> Any:
    """pandas/numpy values -> what sqlite3 can bind (missing -> None)."""
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    return value.item() if hasattr(value, "item") else value


def _count(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0])


def upsert_matches(
    conn: sqlite3.Connection, df: pd.DataFrame, source: str, now: datetime
) -> UpsertResult:
    """Insert new matches and update existing ones in a single transaction."""
    loaded_at = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    before = _count(conn)
    last_team_id = int(conn.execute("SELECT COALESCE(MAX(team_id), 0) FROM teams").fetchone()[0])
    with conn:
        for record in df.to_dict("records"):
            row = {c: _plain(record[c]) for c in CANONICAL_MATCH_COLUMNS}
            row["home_team_id"] = resolve_team(conn, source, row["home_team"], create=True)
            row["away_team_id"] = resolve_team(conn, source, row["away_team"], create=True)
            row["source"], row["loaded_at_utc"] = source, loaded_at
            conn.execute(_UPSERT_SQL, [row[c] for c in _COLUMNS])
    inserted = _count(conn) - before
    new_teams = tuple(r[0] for r in conn.execute(
        "SELECT name FROM teams WHERE team_id > ? ORDER BY team_id", (last_team_id,)))
    return UpsertResult(inserted=inserted, updated=len(df) - inserted, new_teams=new_teams)


def missing_from_source(conn: sqlite3.Connection, competition: str, season: str, source: str,
                        incoming: pd.DataFrame) -> tuple[str, ...]:
    """Matches stored from ``source`` for this season that its latest file no longer contains.

    Usually a corrected date or a changed team spelling: the corrected row was loaded as a new
    match, so the old one is now a duplicate. Reported, never deleted automatically.
    """
    rows = conn.execute(
        "SELECT DISTINCT m.match_date, h.alias, a.alias FROM matches m "
        "JOIN team_aliases h ON h.team_id = m.home_team_id AND h.source = m.source "
        "JOIN team_aliases a ON a.team_id = m.away_team_id AND a.source = m.source "
        "WHERE m.competition = ? AND m.season = ? AND m.source = ? "
        "ORDER BY m.match_date, h.alias",
        (competition, season, source),
    ).fetchall()
    present = set(zip(incoming["match_date"], incoming["home_team"], incoming["away_team"]))
    return tuple(f"{competition} {season} {d} {h} v {a}" for d, h, a in rows
                 if (d, h, a) not in present)


def season_counts(conn: sqlite3.Connection) -> pd.DataFrame:
    """Matches loaded per competition and season, with the first and last match date."""
    rows = conn.execute(
        "SELECT competition, season, COUNT(*) AS matches, "
        "MIN(match_date) AS first_date, MAX(match_date) AS last_date "
        "FROM matches GROUP BY competition, season ORDER BY competition, season"
    ).fetchall()
    columns = ["competition", "season", "matches", "first_date", "last_date"]
    return pd.DataFrame([dict(r) for r in rows], columns=columns)
