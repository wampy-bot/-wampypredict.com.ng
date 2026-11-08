"""Loading match history: fetch -> check -> store, one season at a time."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

from fpred.db.matches import missing_from_source, upsert_matches
from fpred.db.odds import upsert_odds
from fpred.quality import check_matches
from fpred.sources.base import DataSource, OddsSource, SourceError
from fpred.sources.football_data_uk import current_season_start, season_label

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SeasonSummary:
    season: str
    parsed: int
    inserted: int
    updated: int
    errors: int
    warnings: int
    failed: str | None
    missing_from_source: tuple[str, ...] = ()
    new_teams: tuple[str, ...] = ()
    odds: int = 0


def last_n_seasons(today: date, n: int) -> list[int]:
    """The last ``n`` season start years, oldest first, ending with the current season."""
    current = current_season_start(today)
    return list(range(current - n + 1, current + 1))


def _load_season(conn: sqlite3.Connection, source: DataSource, competition: str, start: int,
                 now: datetime) -> SeasonSummary:
    label = season_label(start)
    matches = source.fetch_matches(competition, start)
    result = check_matches(matches)
    for issue in result.issues:
        level = logging.WARNING if issue.level == "error" else logging.INFO
        log.log(level, "%s %s: %s (%s)", issue.level, issue.kind, issue.row, issue.detail)
    written = upsert_matches(conn, result.clean, source.capabilities.name, now)
    missing = missing_from_source(conn, competition, label, source.capabilities.name, matches)
    for row in missing:
        log.warning("in the database but no longer in the source file: %s", row)
    odds_written = 0
    if isinstance(source, OddsSource):
        odds = source.fetch_odds(competition, start)
        odds_written = upsert_odds(conn, odds, source.capabilities.name)
    errors = sum(1 for i in result.issues if i.level == "error")
    return SeasonSummary(
        season=label,
        parsed=len(matches),
        inserted=written.inserted,
        updated=written.updated,
        errors=errors,
        warnings=len(result.issues) - errors + len(missing),
        failed=None,
        missing_from_source=missing,
        new_teams=written.new_teams,
        odds=odds_written,
    )


def load_history(
    conn: sqlite3.Connection,
    source: DataSource,
    competition: str,
    season_starts: list[int],
    now: datetime,
) -> list[SeasonSummary]:
    """Load each season; a season that fails is reported and the rest still load."""
    summaries: list[SeasonSummary] = []
    for start in season_starts:
        label = season_label(start)
        try:
            summaries.append(_load_season(conn, source, competition, start, now))
        except SourceError as exc:
            log.error("%s %s not loaded: %s", competition, label, exc)
            summaries.append(SeasonSummary(label, 0, 0, 0, 0, 0, str(exc)))
        except Exception as exc:  # last resort: report it and keep going with the next season
            log.exception("%s %s not loaded: unexpected error", competition, label)
            summaries.append(SeasonSummary(label, 0, 0, 0, 0, 0, f"{type(exc).__name__}: {exc}"))
    return summaries
