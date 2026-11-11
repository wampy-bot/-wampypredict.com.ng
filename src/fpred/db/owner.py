"""What the owner chose: favourite teams, the slip and its filters.

Kept in its own file (``data/owner.db``), apart from the football database, because it can't be
rebuilt from the raw downloads. Every function commits its own change.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fpred.slip import Filters

OWNER_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS favourites (team TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS slip_items (
  item_id INTEGER PRIMARY KEY,
  competition TEXT NOT NULL, match_date TEXT NOT NULL, kickoff_utc TEXT,
  home TEXT NOT NULL, away TEXT NOT NULL,
  key TEXT NOT NULL, label TEXT NOT NULL,
  pinned INTEGER NOT NULL DEFAULT 0, book_odds REAL,
  UNIQUE (competition, match_date, home, away, key));
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT);
"""


def connect_owner(path: Path) -> sqlite3.Connection:
    """Open (or create) the owner's database with its tables."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(OWNER_SCHEMA_SQL)
    conn.commit()
    return conn


def favourites(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT team FROM favourites")}


def set_favourite(conn: sqlite3.Connection, team: str, on: bool) -> None:
    if on:
        conn.execute("INSERT OR IGNORE INTO favourites (team) VALUES (?)", (team,))
    else:
        conn.execute("DELETE FROM favourites WHERE team = ?", (team,))
    conn.commit()


def add_pick(conn: sqlite3.Connection, competition: str, match_date: str, kickoff_utc: str | None,
             home: str, away: str, key: str, label: str) -> None:
    """Put a selection on the slip; adding the same one again changes nothing."""
    conn.execute(
        "INSERT OR IGNORE INTO slip_items (competition, match_date, kickoff_utc, home, away, key, "
        "label) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (competition, match_date, kickoff_utc, home, away, key, label))
    conn.commit()


def picks(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM slip_items ORDER BY item_id").fetchall()


def set_pinned(conn: sqlite3.Connection, item_id: int, on: bool) -> None:
    conn.execute("UPDATE slip_items SET pinned = ? WHERE item_id = ?", (int(on), item_id))
    conn.commit()


def set_book_odds(conn: sqlite3.Connection, item_id: int, odds: float | None) -> None:
    conn.execute("UPDATE slip_items SET book_odds = ? WHERE item_id = ?", (odds, item_id))
    conn.commit()


def remove_pick(conn: sqlite3.Connection, item_id: int) -> None:
    conn.execute("DELETE FROM slip_items WHERE item_id = ?", (item_id,))
    conn.commit()


def clear_picks(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM slip_items")
    conn.commit()


def load_filters(conn: sqlite3.Connection) -> Filters:
    saved = dict(conn.execute("SELECT name, value FROM settings WHERE name LIKE 'slip_%'"))
    return Filters.clean(saved.get("slip_level", ""), saved.get("slip_odds_min", ""),
                         saved.get("slip_odds_max", ""), saved.get("slip_side", ""))


def save_filters(conn: sqlite3.Connection, filters: Filters) -> None:
    values = {"slip_level": str(filters.level), "slip_side": filters.side,
              "slip_odds_min": "" if filters.odds_min is None else str(filters.odds_min),
              "slip_odds_max": "" if filters.odds_max is None else str(filters.odds_max)}
    conn.executemany("INSERT OR REPLACE INTO settings (name, value) VALUES (?, ?)", values.items())
    conn.commit()
