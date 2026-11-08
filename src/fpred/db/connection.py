"""Opening the database and creating its tables."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fpred.db.schema import SCHEMA_SQL


def connect(db_path: Path) -> sqlite3.Connection:
    """Open (or create) the database file with foreign keys enforced."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create any missing tables; safe to run on every start."""
    conn.executescript(SCHEMA_SQL)
    conn.commit()
