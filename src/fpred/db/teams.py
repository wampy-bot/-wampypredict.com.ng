"""One canonical ID per team, reached through per-source aliases.

The primary source (football-data.co.uk) creates teams. Other sources may only match
existing aliases; a name they can't match is recorded in ``unmatched_names`` for a person
to resolve, and never guessed. Callers own the transaction (nothing here commits).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def resolve_team(conn: sqlite3.Connection, source: str, name: str, *, create: bool) -> int | None:
    """Team ID for ``name`` as spelled by ``source``; ``None`` if unknown and ``create`` is off."""
    row = conn.execute(
        "SELECT team_id FROM team_aliases WHERE source = ? AND alias = ?", (source, name)
    ).fetchone()
    if row is not None:
        return int(row[0])
    if not create:
        conn.execute(
            "INSERT OR IGNORE INTO unmatched_names (source, name, first_seen_utc) VALUES (?, ?, ?)",
            (source, name, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
        )
        return None
    conn.execute("INSERT OR IGNORE INTO teams (name) VALUES (?)", (name,))
    team_id = int(conn.execute("SELECT team_id FROM teams WHERE name = ?", (name,)).fetchone()[0])
    conn.execute(
        "INSERT INTO team_aliases (source, alias, team_id) VALUES (?, ?, ?)", (source, name, team_id)
    )
    return team_id


def list_unmatched(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    rows = conn.execute("SELECT source, name FROM unmatched_names ORDER BY source, name").fetchall()
    return [(r[0], r[1]) for r in rows]
