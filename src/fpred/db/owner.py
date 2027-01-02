"""What can't be rebuilt from the raw downloads: the owner's choices (favourite teams, the
slip and its filters, typed odds), the frozen predictions, and the tester passes with the
ideas sent through them.

Kept in its own file (``data/owner.db``), apart from the football database. Every function
commits its own change.

A prediction is frozen when issued: one copy per match per day, written once and never edited.
The one that counts for a match is the last issue made before its kickoff.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from fpred.slip import Filters

if TYPE_CHECKING:
    from fpred.predict import MatchPrediction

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
CREATE TABLE IF NOT EXISTS predictions (
  competition TEXT NOT NULL, match_date TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
  kickoff_utc TEXT, issued_on TEXT NOT NULL, issued_utc TEXT NOT NULL,
  market TEXT NOT NULL, key TEXT NOT NULL, label TEXT NOT NULL,
  chance REAL NOT NULL, verdict TEXT NOT NULL, little_data INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (competition, match_date, home, away, key, issued_on));
CREATE TABLE IF NOT EXISTS typed_odds (
  competition TEXT NOT NULL, match_date TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
  kickoff_utc TEXT, key TEXT NOT NULL, label TEXT NOT NULL,
  odds REAL NOT NULL, chance REAL NOT NULL, verdict TEXT NOT NULL, typed_utc TEXT NOT NULL,
  PRIMARY KEY (competition, match_date, home, away, key));
CREATE TABLE IF NOT EXISTS forebet (
  competition TEXT NOT NULL, match_date TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
  kickoff_utc TEXT, pick TEXT NOT NULL, p_home REAL, p_draw REAL, p_away REAL,
  entered_utc TEXT NOT NULL,
  PRIMARY KEY (competition, match_date, home, away));
CREATE TABLE IF NOT EXISTS forebet_picks (
  competition TEXT NOT NULL, match_date TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
  kickoff_utc TEXT, market TEXT NOT NULL, side TEXT NOT NULL, line REAL,
  app_chance REAL, verdict TEXT NOT NULL, entered_utc TEXT NOT NULL,
  PRIMARY KEY (competition, match_date, home, away, market));
CREATE TABLE IF NOT EXISTS disagree (
  competition TEXT NOT NULL, match_date TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
  kickoff_utc TEXT, key TEXT NOT NULL, label TEXT NOT NULL, chance REAL NOT NULL,
  flagged_utc TEXT NOT NULL,
  PRIMARY KEY (competition, match_date, home, away, key));
CREATE TABLE IF NOT EXISTS guest_passes (
  pass_id INTEGER PRIMARY KEY, name TEXT NOT NULL, code TEXT NOT NULL UNIQUE,
  made_utc TEXT NOT NULL, ends_utc TEXT NOT NULL, stopped_utc TEXT);
CREATE TABLE IF NOT EXISTS ideas (
  idea_id INTEGER PRIMARY KEY, written_utc TEXT NOT NULL, pass_id INTEGER,
  who TEXT NOT NULL, page TEXT NOT NULL, text TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS booking_codes (
  slip TEXT PRIMARY KEY, code TEXT NOT NULL, odds TEXT NOT NULL, who TEXT NOT NULL,
  made_on TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS booking_lookups (
  who TEXT NOT NULL, made_on TEXT NOT NULL, games INTEGER NOT NULL);
"""
VISITOR_DAYS = 30     # a visitor's slip file is deleted after this long without a change
_STAMP = "%Y-%m-%dT%H:%M:%SZ"


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(_STAMP)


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


def drop_old_picks(conn: sqlite3.Connection, today: date) -> None:
    """Take picks from earlier days off the slip; typed odds keep their own record."""
    conn.execute("DELETE FROM slip_items WHERE match_date < ?", (today.isoformat(),))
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


def get_setting(conn: sqlite3.Connection, name: str) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return None if row is None else row[0]


def set_setting(conn: sqlite3.Connection, name: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO settings (name, value) VALUES (?, ?)", (name, value))
    conn.commit()


def freeze(conn: sqlite3.Connection, competition: str, match_date: str, kickoff_utc: str | None,
           prediction: MatchPrediction, issued_on: date, now: datetime) -> int:
    """Store today's copy of every line of ``prediction``; returns how many rows were new.

    A second call on the same day changes nothing, so a frozen row is never edited and a day's
    copy is always one whole prediction: when new results move a ladder line between two runs
    (say 8.5 corners to 9.5), the later run does not add its lines to the first run's copy.
    """
    if conn.execute(
            f"SELECT 1 FROM predictions WHERE {_MATCH} AND issued_on = ? LIMIT 1",
            (competition, match_date, prediction.home, prediction.away,
             issued_on.isoformat())).fetchone():
        return 0
    rows = [(competition, match_date, prediction.home, prediction.away, kickoff_utc,
             issued_on.isoformat(), _stamp(now), card.title, line.key, line.label,
             float(line.chance), line.verdict, int(bool(prediction.little_data)))
            for card in prediction.cards for line in card.lines]
    before = conn.total_changes
    conn.executemany(
        "INSERT OR IGNORE INTO predictions (competition, match_date, home, away, kickoff_utc, "
        "issued_on, issued_utc, market, key, label, chance, verdict, little_data) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    return conn.total_changes - before


def frozen(conn: sqlite3.Connection, first: str = "0000-00-00",
           last: str = "9999-99-99") -> list[sqlite3.Row]:
    """For each match (with a match date from ``first`` to ``last``, ISO, inclusive), every line
    of its last issue made before kickoff.

    "Before kickoff" = issued no later than the match day and, where the kickoff time is known,
    before that time. An issue made on the match day uses only matches from earlier days.
    """
    return conn.execute(
        "SELECT p.* FROM predictions p JOIN ("
        "  SELECT competition, match_date, home, away, MAX(issued_on) AS issued_on "
        "  FROM predictions WHERE issued_on <= match_date "
        "  AND (kickoff_utc IS NULL OR issued_utc < kickoff_utc) "
        "  AND match_date >= ? AND match_date <= ? "
        "  GROUP BY competition, match_date, home, away) last "
        "USING (competition, match_date, home, away, issued_on) "
        "ORDER BY p.match_date, p.competition, p.home, p.rowid", (first, last)).fetchall()


def record_odds(conn: sqlite3.Connection, competition: str, match_date: str, home: str,
                away: str, kickoff_utc: str | None, key: str, label: str, odds: float,
                chance: float, verdict: str, now: datetime) -> None:
    """Remember the odds the owner typed for a line, with the chance shown at that moment.
    Typing again replaces the earlier entry."""
    conn.execute(
        "INSERT OR REPLACE INTO typed_odds (competition, match_date, home, away, kickoff_utc, "
        "key, label, odds, chance, verdict, typed_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (competition, match_date, home, away, kickoff_utc, key, label, odds, chance, verdict,
         _stamp(now)))
    conn.commit()


def forget_odds(conn: sqlite3.Connection, competition: str, match_date: str, home: str,
                away: str, key: str) -> None:
    conn.execute("DELETE FROM typed_odds WHERE competition = ? AND match_date = ? AND home = ? "
                 "AND away = ? AND key = ?", (competition, match_date, home, away, key))
    conn.commit()


def typed_odds(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM typed_odds ORDER BY match_date, typed_utc, key").fetchall()


_MATCH = "competition = ? AND match_date = ? AND home = ? AND away = ?"


def save_forebet(conn: sqlite3.Connection, competition: str, match_date: str, home: str,
                 away: str, kickoff_utc: str | None, pick: str,
                 chances: tuple[float, float, float] | None, now: datetime) -> None:
    """What Forebet says for a match, typed by the owner: its pick ("1", "X" or "2") and,
    if typed, its three chances. Typing again replaces the entry."""
    p_home, p_draw, p_away = chances if chances is not None else (None, None, None)
    conn.execute(
        "INSERT OR REPLACE INTO forebet (competition, match_date, home, away, kickoff_utc, pick, "
        "p_home, p_draw, p_away, entered_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (competition, match_date, home, away, kickoff_utc, pick, p_home, p_draw, p_away,
         _stamp(now)))
    conn.commit()


def delete_forebet(conn: sqlite3.Connection, competition: str, match_date: str, home: str,
                   away: str) -> None:
    conn.execute(f"DELETE FROM forebet WHERE {_MATCH}", (competition, match_date, home, away))
    conn.commit()


def forebets(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM forebet ORDER BY match_date, home").fetchall()


def save_forebet_pick(conn: sqlite3.Connection, competition: str, match_date: str, home: str,
                      away: str, kickoff_utc: str | None, market: str, side: str,
                      line: float | None, app_chance: float | None, verdict: str,
                      now: datetime) -> None:
    """One more Forebet pick the owner typed for a match: ``market`` is "ou25", "btts" or
    "corners", ``side`` is over/under or yes/no, ``line`` is the corners line. ``app_chance``
    is this app's chance of the over (or yes) side when the pick was typed, None if it had
    none. Typing again replaces the pick."""
    conn.execute(
        "INSERT OR REPLACE INTO forebet_picks (competition, match_date, home, away, kickoff_utc, "
        "market, side, line, app_chance, verdict, entered_utc) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (competition, match_date, home, away, kickoff_utc, market, side, line, app_chance,
         verdict, _stamp(now)))
    conn.commit()


def delete_forebet_pick(conn: sqlite3.Connection, competition: str, match_date: str, home: str,
                        away: str, market: str) -> None:
    conn.execute(f"DELETE FROM forebet_picks WHERE {_MATCH} AND market = ?",
                 (competition, match_date, home, away, market))
    conn.commit()


def forebet_picks(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM forebet_picks ORDER BY match_date, home, market").fetchall()


def set_disagree(conn: sqlite3.Connection, competition: str, match_date: str, home: str,
                 away: str, kickoff_utc: str | None, key: str, label: str, chance: float,
                 on: bool, now: datetime) -> None:
    """Flag (or unflag) a line the owner disagrees with, keeping the chance shown at the time."""
    if on:
        conn.execute(
            "INSERT OR IGNORE INTO disagree (competition, match_date, home, away, kickoff_utc, "
            "key, label, chance, flagged_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (competition, match_date, home, away, kickoff_utc, key, label, chance, _stamp(now)))
    else:
        conn.execute(f"DELETE FROM disagree WHERE {_MATCH} AND key = ?",
                     (competition, match_date, home, away, key))
    conn.commit()


def disagrees(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM disagree ORDER BY match_date, home, flagged_utc").fetchall()


# --- tester passes and their ideas ---------------------------------------------------------
# A pass lets someone the owner trusts look around for a while; ``pass_id`` NULL on an idea
# means the owner wrote it.

def make_pass(conn: sqlite3.Connection, name: str, code: str, made: datetime,
              ends: datetime) -> int:
    """Store a new pass; raises ``sqlite3.IntegrityError`` if ``code`` is already used."""
    cursor = conn.execute(
        "INSERT INTO guest_passes (name, code, made_utc, ends_utc) VALUES (?, ?, ?, ?)",
        (name, code, _stamp(made), _stamp(ends)))
    conn.commit()
    return int(cursor.lastrowid)


def live_pass(conn: sqlite3.Connection, now: datetime, *, pass_id: int | None = None,
              code: str | None = None) -> sqlite3.Row | None:
    """The pass with this id or code if it has neither ended nor been stopped."""
    column, value = ("pass_id", pass_id) if pass_id is not None else ("code", code)
    return conn.execute(
        f"SELECT * FROM guest_passes WHERE {column} = ? AND stopped_utc IS NULL "
        "AND ends_utc > ?", (value, _stamp(now))).fetchone()


def stop_pass(conn: sqlite3.Connection, pass_id: int, now: datetime) -> None:
    conn.execute("UPDATE guest_passes SET stopped_utc = ? WHERE pass_id = ? "
                 "AND stopped_utc IS NULL", (_stamp(now), pass_id))
    conn.commit()


def passes(conn: sqlite3.Connection, since: datetime) -> list[sqlite3.Row]:
    """Passes that end (or ended) after ``since``, newest first."""
    return conn.execute("SELECT * FROM guest_passes WHERE ends_utc > ? ORDER BY pass_id DESC",
                        (_stamp(since),)).fetchall()


def add_idea(conn: sqlite3.Connection, pass_id: int | None, who: str, page: str, text: str,
             now: datetime) -> None:
    conn.execute("INSERT INTO ideas (written_utc, pass_id, who, page, text) VALUES (?, ?, ?, ?, ?)",
                 (_stamp(now), pass_id, who, page, text))
    conn.commit()


def ideas(conn: sqlite3.Connection, *, pass_id: int | None = None,
          everyone: bool = False) -> list[sqlite3.Row]:
    """Newest first: everyone's (for the owner) or the ideas sent with one pass."""
    if everyone:
        return conn.execute("SELECT * FROM ideas ORDER BY idea_id DESC").fetchall()
    return conn.execute("SELECT * FROM ideas WHERE pass_id = ? ORDER BY idea_id DESC",
                        (pass_id,)).fetchall()


def set_idea_done(conn: sqlite3.Connection, idea_id: int, on: bool) -> None:
    conn.execute("UPDATE ideas SET done = ? WHERE idea_id = ?", (int(on), idea_id))
    conn.commit()
