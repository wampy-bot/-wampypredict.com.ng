"""Bookmaker odds stored next to the matches they belong to."""

from __future__ import annotations

import sqlite3

import pandas as pd

_MATCH_LOOKUP = (
    "SELECT m.match_id FROM matches m "
    "JOIN team_aliases h ON h.team_id = m.home_team_id AND h.source = ? "
    "JOIN team_aliases a ON a.team_id = m.away_team_id AND a.source = ? "
    "WHERE m.competition = ? AND m.season = ? AND m.match_date = ? AND h.alias = ? AND a.alias = ?"
)
_UPSERT = (
    "INSERT INTO odds (match_id, bookmaker, market, selection, is_closing, price) "
    "VALUES (?, ?, ?, ?, ?, ?) "
    "ON CONFLICT (match_id, bookmaker, market, selection, is_closing) DO UPDATE SET price = excluded.price"
)
_SELECTIONS = {"1X2": {"H", "D", "A"}, "OU2.5": {"over", "under"}}
_BENCHMARK_COLUMNS = ["match_id", "market", "selection", "price"]


def upsert_odds(conn: sqlite3.Connection, odds: pd.DataFrame, source: str) -> int:
    """Store odds for matches already loaded from ``source``; returns how many rows were written.

    Odds for a match that isn't stored (for example one rejected by the quality checks) are skipped.
    """
    match_ids: dict[tuple[str, str, str, str, str], int | None] = {}
    written = 0
    with conn:
        for r in odds.to_dict("records"):
            key = (r["competition"], r["season"], r["match_date"], r["home_team"], r["away_team"])
            if key not in match_ids:
                found = conn.execute(_MATCH_LOOKUP, (source, source, *key)).fetchone()
                match_ids[key] = int(found[0]) if found else None
            match_id = match_ids[key]
            if match_id is None:
                continue
            conn.execute(_UPSERT, (match_id, r["bookmaker"], r["market"], r["selection"],
                                   int(bool(r["is_closing"])), float(r["price"])))
            written += 1
    return written


def benchmark_odds(conn: sqlite3.Connection, competition: str, seasons: list[str]) -> pd.DataFrame:
    """One complete set of prices per match and market: closing if complete, else pre-match."""
    if not seasons:
        return pd.DataFrame(columns=_BENCHMARK_COLUMNS)
    placeholders = ", ".join("?" * len(seasons))
    df = pd.read_sql_query(
        "SELECT o.match_id, o.market, o.selection, o.is_closing, o.price FROM odds o "
        f"JOIN matches m ON m.match_id = o.match_id "
        f"WHERE m.competition = ? AND m.season IN ({placeholders})",
        conn, params=[competition, *seasons],
    )
    chosen = []
    for (_, market), group in df.groupby(["match_id", "market"]):
        for closing in (1, 0):
            part = group[group["is_closing"] == closing]
            if set(part["selection"]) == _SELECTIONS.get(market, set()):
                chosen.append(part[_BENCHMARK_COLUMNS])
                break
    if not chosen:
        return pd.DataFrame(columns=_BENCHMARK_COLUMNS)
    return pd.concat(chosen, ignore_index=True)
