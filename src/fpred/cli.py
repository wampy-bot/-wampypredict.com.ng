"""Command line: ``fpred load-history``, ``fpred status`` and ``fpred replay``.

This is the only module that prints; everything else logs.
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import date, datetime, timezone

from fpred.config import Paths, get_paths
from fpred.db.connection import connect, init_db
from fpred.db.matches import season_counts
from fpred.db.odds import benchmark_odds
from fpred.db.teams import list_unmatched
from fpred.evaluate.replay import replay
from fpred.evaluate.report import build_report, markdown_table, write_report
from fpred.logging_setup import setup_logging
from fpred.pipeline import last_n_seasons, load_history
from fpred.sources.football_data_uk import FootballDataUK, season_label
from fpred.sources.http import Fetcher, http_get
from fpred.sources.raw_store import RawStore


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fpred", description="Football predictor tools.")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("load-history", help="download and load past seasons")
    load.add_argument("--competition", default="E0", type=str.upper,
                      choices=FootballDataUK.capabilities.competitions,
                      help="football-data.co.uk code (E0 = Premier League)")
    load.add_argument("--seasons", type=int, default=10, help="how many seasons, ending with this one")
    commands.add_parser("status", help="show what is loaded")
    check = commands.add_parser("replay", help="test the goals model on past seasons")
    check.add_argument("--competition", default="E0", type=str.upper,
                       choices=FootballDataUK.capabilities.competitions)
    check.add_argument("--seasons", type=int, default=4, help="how many seasons, ending with this one")
    return parser


def _replay(conn: sqlite3.Connection, paths: Paths, competition: str, seasons: int,
            today: date) -> int:
    labels = [season_label(s) for s in last_n_seasons(today, seasons)]
    predictions = replay(conn, competition, labels)
    if predictions.empty:
        print(f"No {competition} matches stored for {', '.join(labels)}. Run: uv run fpred load-history")
        return 1
    report = build_report(predictions, benchmark_odds(conn, competition, labels))
    path = paths.reports / f"replay_{competition}.md"
    write_report(report, path)
    print(f"Replayed {len(predictions)} {competition} matches ({labels[0]} to {labels[-1]}). "
          "Lower is better; 'book' = bookmakers on the matches with odds.")
    print(markdown_table(report.summary))
    print(f"{report.little_data} predictions involved a team with little data (fewer than 10 matches).")
    print(f"Full report: {path}")
    return 0


def _load_history(conn: sqlite3.Connection, paths: Paths, competition: str, seasons: int,
                  fetcher: Fetcher, today: date) -> int:
    source = FootballDataUK(RawStore(paths.raw), fetcher=fetcher, today=lambda: today)
    summaries = load_history(conn, source, competition, last_n_seasons(today, seasons),
                             datetime.now(timezone.utc))
    for s in summaries:
        if s.failed:
            print(f"{competition}  {s.season}  FAILED: {s.failed}")
        else:
            print(f"{competition}  {s.season}  {s.parsed} rows  {s.inserted} new  {s.updated} updated"
                  f"  {s.errors} errors  {s.warnings} warnings  {s.odds} odds")
            for row in s.missing_from_source:
                print(f"    in the database but no longer in the source file: {row}")
    new_teams = [team for s in summaries for team in s.new_teams]
    if new_teams:
        print(f"New teams: {', '.join(new_teams)}")
    failed = sum(1 for s in summaries if s.failed)
    print(f"Total: {sum(s.inserted for s in summaries)} new, "
          f"{sum(s.updated for s in summaries)} updated, {failed} seasons failed")
    return 1 if failed else 0


def _status(conn: sqlite3.Connection) -> int:
    counts = season_counts(conn)
    if counts.empty:
        print("No matches loaded yet. Run: uv run fpred load-history")
    for r in counts.itertuples():
        print(f"{r.competition}  {r.season}  {r.matches} matches  {r.first_date} to {r.last_date}")
    unmatched = list_unmatched(conn)
    if unmatched:
        print("Team names no source could match (a person needs to map these):")
        for source, name in unmatched:
            print(f"  {source}: {name}")
    return 0


def main(argv: list[str] | None = None, *, paths: Paths | None = None,
         fetcher: Fetcher | None = None, today: date | None = None) -> int:
    args = _parser().parse_args(argv)
    setup_logging()
    paths = paths or get_paths()
    paths.ensure()
    conn = connect(paths.db)
    try:
        init_db(conn)
        day = today or datetime.now(timezone.utc).date()
        if args.command == "load-history":
            return _load_history(conn, paths, args.competition, args.seasons,
                                 fetcher or http_get, day)
        if args.command == "replay":
            return _replay(conn, paths, args.competition, args.seasons, day)
        return _status(conn)
    finally:
        conn.close()
