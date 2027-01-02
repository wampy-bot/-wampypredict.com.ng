"""The daily job (spec 10.4): refresh results, freeze the coming week's predictions, and count
what has been settled.

Windows Task Scheduler runs it at 08:00, 12:00 and 18:00, so a morning without internet is tried
again later the same day. Running it again on the same day does no harm: results are updated in
place, and a match's frozen copy for the day is the first one made, never added to. If the PC was
off, the next run catches up on results, because the current season's file always holds every
match played so far. Predictions can't be caught up: a day with no run has no frozen copy, and the
report card only ever scores copies frozen before kickoff.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from fpred.config import Paths
from fpred.db import owner as store
from fpred.db.connection import connect, init_db
from fpred.leagues import EURO
from fpred.pipeline import load_history
from fpred.predict import Predictor
from fpred.settle import results_between
from fpred.sources.base import SourceError
from fpred.sources.football_data_uk import current_season_start
from fpred.timing import kicked_off

log = logging.getLogger(__name__)

DAYS_AHEAD = 7
LAST_RUN = "daily_last_run"
SOURCE_WARNINGS = "source_warnings"


@dataclass
class DailySummary:
    new_results: int = 0
    updated_results: int = 0
    failed: list[str] = field(default_factory=list)       # leagues whose results did not load
    fixtures_error: str | None = None
    fixtures: int = 0                                     # open matches in the next 7 days
    frozen_matches: int = 0                               # of those, with a frozen copy for today
    new_lines: int = 0                                    # lines written by this run
    skipped: list[str] = field(default_factory=list)      # matches or leagues with no prediction
    settled_matches: int = 0                              # frozen matches that now have a result
    waiting_matches: int = 0                              # frozen matches still to be played
    backups: list = field(default_factory=list)           # one report per backup source
    cups_error: str | None = None                         # why the European cups did not load

    @property
    def ok(self) -> bool:
        return not self.failed and self.fixtures_error is None


def run_daily(paths: Paths, source, today: date, now: datetime) -> DailySummary:
    """``source`` is a ``DataSource`` that can also ``fetch_fixtures(competitions)``."""
    summary = DailySummary()
    codes = tuple(source.capabilities.competitions)
    refresh_cups = getattr(source, "refresh_cups", None)
    freeze_codes = (*codes, *EURO) if refresh_cups is not None else codes
    season = current_season_start(today)

    conn = connect(paths.db)
    try:
        init_db(conn)
        for code in codes:
            for result in load_history(conn, source, code, [season], now):
                if result.failed:
                    summary.failed.append(f"{code} {result.season}: {result.failed}")
                summary.new_results += result.inserted
                summary.updated_results += result.updated
        refresh = getattr(source, "refresh_backups", None)
        if refresh is not None:
            try:
                summary.backups = refresh(conn, today, now)
            except Exception:  # a backup must never stop the main job
                log.exception("backup fixture sources failed")
        if refresh_cups is not None:
            try:
                cups = refresh_cups(conn, today, now)
                summary.new_results += cups.results
                summary.cups_error = cups.error
            except Exception:  # the cups must never stop the main job
                log.exception("European cups failed")
                summary.failed.append("European cups: crashed, see the log")
    finally:
        conn.close()

    owner = store.connect_owner(paths.owner_db)
    try:
        store.drop_old_picks(owner, today)
        _forget_visitors(paths, now)
        try:
            # always ask again: a new round may have been published since the last run
            table = source.fetch_fixtures(freeze_codes, max_age=timedelta(0))
        except SourceError as exc:
            log.warning("no fixtures: %s", exc)
            summary.fixtures_error = str(exc)
            table = None
        if table is not None:
            _freeze_week(paths, source, owner, table, freeze_codes, today, now, summary)
        _count_settled(paths, owner, summary)
        warnings = [f"{b.name}: {b.error}" for b in summary.backups if b.error]
        if summary.cups_error:
            warnings.append(f"European cups: {summary.cups_error}")
        store.set_setting(owner, SOURCE_WARNINGS, "; ".join(warnings))
        store.set_setting(owner, LAST_RUN,
                          now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    finally:
        owner.close()
    return summary


def _forget_visitors(paths: Paths, now: datetime) -> None:
    """Delete the slip files of visitors who have saved nothing for VISITOR_DAYS."""
    oldest = (now - timedelta(days=store.VISITOR_DAYS)).timestamp()
    for file in (paths.data / "visitors").glob("*.db"):
        if file.stat().st_mtime < oldest:
            file.unlink(missing_ok=True)


def _freeze_week(paths: Paths, source, owner, table, codes: tuple[str, ...], today: date,
                 now: datetime, summary: DailySummary) -> None:
    last = (today + timedelta(days=DAYS_AHEAD - 1)).isoformat()
    predictors: dict[str, Predictor] = {}
    no_model: set[str] = set()
    fixture_odds = getattr(source, "fixture_odds", None)
    prices = fixture_odds(tuple(source.capabilities.competitions)) if fixture_odds else {}
    for row in table.to_dict("records"):
        code, match_date = row["competition"], row["match_date"]
        kickoff = row["kickoff_utc"] if isinstance(row["kickoff_utc"], str) else None
        if (code not in codes or not today.isoformat() <= match_date <= last
                or kicked_off(match_date, kickoff, now, today)):
            continue
        summary.fixtures += 1
        if code in no_model:
            continue
        predictor = predictors.setdefault(code, Predictor(
            paths.db, paths.goals_settings(code), code, paths.count_settings(code),
            prices=lambda: prices))
        try:
            prediction = predictor.predict(row["home_team"], row["away_team"], today)
        except ValueError as exc:
            no_model.add(code)
            summary.skipped.append(f"{code}: {exc}")
            continue
        summary.new_lines += store.freeze(owner, code, match_date, kickoff, prediction, today, now)
        summary.frozen_matches += 1


def _count_settled(paths: Paths, owner, summary: DailySummary) -> None:
    matches = {(r["competition"], r["match_date"], r["home"], r["away"])
               for r in store.frozen(owner)}
    if not matches:
        return
    dates = [m[1] for m in matches]
    conn = connect(paths.db)
    try:
        results = results_between(conn, min(dates), max(dates))
    finally:
        conn.close()
    summary.settled_matches = sum(1 for m in matches if m in results)
    summary.waiting_matches = len(matches) - summary.settled_matches
