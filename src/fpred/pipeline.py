"""Loading match history: fetch -> check -> store, one season at a time."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

from fpred.db.matches import upsert_matches
from fpred.quality import check_matches
from fpred.sources.base import DataSource, SourceError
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


def last_n_seasons(today: date, n: int) -> list[int]:
    """The last ``n`` season start years, oldest first, ending with the current season."""
    current = current_season_start(today)
    return list(range(current - n + 1, current + 1))


def load_history(
    conn: sqlite3.Connection,
    source: DataSource,
    competition: str,
    season_starts: list[int],
    now: datetime,
) -> list[SeasonSummary]:
    """Load each season; a season that can't be fetched is reported and the rest still load."""
    summaries: list[SeasonSummary] = []
    for start in season_starts:
        label = season_label(start)
        try:
            matches = source.fetch_matches(competition, start)
        except SourceError as exc:
            log.error("%s %s not loaded: %s", competition, label, exc)
            summaries.append(SeasonSummary(label, 0, 0, 0, 0, 0, str(exc)))
            continue
        result = check_matches(matches)
        for issue in result.issues:
            level = logging.WARNING if issue.level == "error" else logging.INFO
            log.log(level, "%s %s: %s (%s)", issue.level, issue.kind, issue.row, issue.detail)
        written = upsert_matches(conn, result.clean, source.capabilities.name, now)
        errors = sum(1 for i in result.issues if i.level == "error")
        summaries.append(SeasonSummary(
            season=label,
            parsed=len(matches),
            inserted=written.inserted,
            updated=written.updated,
            errors=errors,
            warnings=len(result.issues) - errors,
            failed=None,
        ))
    return summaries
