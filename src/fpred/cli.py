"""Command line: ``fpred load-history``, ``status``, ``replay``, ``tune``, ``tune-counts``,
``daily`` and ``serve``.

This is the only module that prints; everything else logs.
"""

from __future__ import annotations

import argparse
import os
import secrets
import socket
import sqlite3
from collections.abc import Callable
from datetime import date, datetime, timezone

from fpred.booking import post_json
from fpred.config import Paths, get_paths, load_env
from fpred.daily import run_daily
from fpred.db.connection import connect, init_db
from fpred.db.matches import season_counts
from fpred.db.odds import benchmark_odds
from fpred.db.teams import list_unmatched
from fpred.evaluate.counts import save_count_settings, tune_counts, write_count_report
from fpred.evaluate.replay import replay
from fpred.evaluate.report import (
    build_report,
    markdown_table,
    tuning_table,
    write_report,
    write_tuning_report,
)
from fpred.evaluate.tuning import save_settings, tune
from fpred.heartbeat import record_good_run
from fpred.logging_setup import setup_logging
from fpred.pipeline import last_n_seasons, load_history
from fpred.leagues import EURO
from fpred.predict import Predictor
from fpred.settle import results_between
from fpred.sources.backups import WithBackups, http_get_json
from fpred.sources.european import HISTORY_START, load_cups
from fpred.sources.football_data_uk import FootballDataUK, season_label
from fpred.sources.http import Fetcher, http_get
from fpred.sources.raw_store import RawStore


_CHOICES = (*FootballDataUK.capabilities.competitions, *EURO, "ALL")
HEARTBEAT_FILE = "last-daily-ok.txt"   # in reports/: written by each good daily run


def competitions_for(choice: str) -> list[str]:
    """``"ALL"`` -> every league the app covers; otherwise just that one."""
    return list(FootballDataUK.capabilities.competitions) if choice == "ALL" else [choice]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fpred", description="Football predictor tools.")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("load-history", help="download and load past seasons")
    load.add_argument("--competition", default="ALL", type=str.upper, choices=_CHOICES,
                      help="football-data.co.uk code (E0 = Premier League), or all")
    load.add_argument("--seasons", type=int, default=10, help="how many seasons, ending with this one")
    commands.add_parser("load-euro", help="load Champions, Europa and Conference League results")
    commands.add_parser("status", help="show what is loaded")
    check = commands.add_parser("replay", help="test the goals model on past seasons")
    check.add_argument("--competition", default="E0", type=str.upper, choices=_CHOICES)
    check.add_argument("--seasons", type=int, default=4, help="how many seasons, ending with this one")
    tuning = commands.add_parser("tune", help="choose settings on older seasons, judge on recent ones")
    tuning.add_argument("--competition", default="E0", type=str.upper, choices=_CHOICES)
    tuning.add_argument("--test-seasons", type=int, default=4,
                        help="recent seasons used only to judge the result")
    tuning.add_argument("--tuning-seasons", type=int, default=3,
                        help="older seasons, just before the test seasons, used to choose settings")
    counts = commands.add_parser(
        "tune-counts", help="test corners, cards, shots, saves, fouls and reds on past seasons")
    counts.add_argument("--competition", default="ALL", type=str.upper, choices=_CHOICES)
    counts.add_argument("--test-seasons", type=int, default=4)
    counts.add_argument("--tuning-seasons", type=int, default=3)
    commands.add_parser(
        "daily", help="refresh results, freeze the next 7 days of predictions, count settled")
    web = commands.add_parser("serve", help="show the predictions as pages for the phone")
    web.add_argument("--port", type=int, default=8000)
    return parser


Server = Callable[[object, str, int], None]


def _run_uvicorn(app: object, host: str, port: int) -> None:
    import uvicorn
    uvicorn.run(app, host=host, port=port, log_level="warning")


def _lan_address() -> str | None:
    """This PC's address on the home network (nothing is sent), or None if there is no network."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # a documentation-only address; UDP connect sends nothing
        return probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()


def _port_in_use(port: int) -> bool:
    """True if a program on this PC already answers on ``port``."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1.0)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _stored_results(paths: Paths, first: str, last: str) -> dict:
    conn = connect(paths.db)
    try:
        return results_between(conn, first, last)
    finally:
        conn.close()


def _serve(paths: Paths, fetcher: Fetcher, server: Server, port: int,
           today: date | None = None) -> int:
    from fpred.web.app import create_app  # imported here so the other commands start fast

    if _port_in_use(port):
        print(f"Port {port} is already used by another program on this PC. "
              f"Try: uv run fpred serve --port {port + 1}")
        return 1

    env = {**load_env(paths.env_file), **os.environ}
    pin = env.get("FPRED_PIN", "").strip()
    secret = env.get("FPRED_SECRET", "").strip()
    if not pin:
        print(f"No FPRED_PIN in {paths.env_file}. The app uses one fixed PIN: add a line "
              "such as FPRED_PIN=123456 to the .env file, then start it again.")
        return 1
    if not secret:
        secret = secrets.token_hex(32)
        print("No FPRED_SECRET in the env file: phones need the PIN again after each restart.")
    source = WithBackups(FootballDataUK(RawStore(paths.raw), fetcher=fetcher),
                         RawStore(paths.raw))
    codes = FootballDataUK.capabilities.competitions
    app = create_app(
        predictors={c: Predictor(paths.db, paths.goals_settings(c), c, paths.count_settings(c),
                                 prices=lambda: source.fixture_odds(codes))
                    for c in (*codes, *EURO)},
        fixtures=lambda: source.fetch_fixtures((*codes, *EURO)), pin=pin, secret=secret,
        owner_db=paths.owner_db, results=lambda first, last: _stored_results(paths, first, last),
        book_odds=lambda: source.fixture_odds(codes), football_db=paths.db,
        referees=lambda: source.fixture_referees(codes),
        heartbeat=paths.reports / HEARTBEAT_FILE,
        booking=post_json(key) if (key := env.get("BOOKING_KEY", "").strip()) else None,
        today=(lambda: today) if today else date.today)
    address = _lan_address()
    print(f"On this PC:    http://localhost:{port}")
    if address and not address.startswith("127."):
        print(f"On your phone: http://{address}:{port}  (same Wi-Fi as this PC)")
    else:
        print(f"On your phone: this PC is not on a network; join the Wi-Fi and start again "
              f"(port :{port})")
    print("Leave this window open. Press Ctrl+C to stop.")
    server(app, "0.0.0.0", port)
    return 0


def _tune(conn: sqlite3.Connection, paths: Paths, competition: str, test_seasons: int,
          tuning_seasons: int, today: date) -> int:
    labels = [season_label(s) for s in last_n_seasons(today, test_seasons + tuning_seasons)]
    tuning_labels, test_labels = labels[:tuning_seasons], labels[tuning_seasons:]
    try:
        result = tune(conn, competition, tuning_labels, test_labels, datetime.now(timezone.utc))
    except ValueError as exc:
        print(f"Can't tune {competition}: {exc}. Run: uv run fpred load-history")
        return 1
    save_settings(result.settings, paths.goals_settings(competition))
    report_path = paths.reports / f"tuning_{competition}.md"
    write_tuning_report(result, report_path)
    print(f"{competition}: chosen prior strength: {result.settings.prior_strength} "
          f"(chosen on {tuning_labels[0]} to {tuning_labels[-1]}; "
          f"judged on {test_labels[0]} to {test_labels[-1]}).")
    print(markdown_table(tuning_table(result)))
    print(f"Settings: {paths.goals_settings(competition)}")
    print(f"Full report: {report_path}")
    return 0


def _daily(paths: Paths, fetcher: Fetcher, today: date, now: datetime | None = None) -> int:
    env = {**load_env(paths.env_file), **os.environ}
    # backups use their own downloader; a test's fake fetcher stands in for it too
    get = http_get_json if fetcher is http_get else (lambda url, headers: fetcher(url))
    source = WithBackups(FootballDataUK(RawStore(paths.raw), fetcher=fetcher, today=lambda: today),
                         RawStore(paths.raw), env, get)
    summary = run_daily(paths, source, today, now or datetime.now(timezone.utc))
    print(f"Results: {summary.new_results} new, {summary.updated_results} checked again.")
    for report in summary.backups:
        if report.error:
            print(f"  backup {report.name}: skipped ({report.error})")
        else:
            print(f"  backup {report.name}: {report.games} games found, "
                  f"{report.new_names} team names learned")
    if summary.cups_error:
        print(f"  European cups: skipped ({summary.cups_error})")
    for failure in summary.failed:
        print(f"  did not load: {failure}")
    if summary.fixtures_error:
        print(f"Fixtures: could not be fetched ({summary.fixtures_error}). "
              "Nothing was frozen today.")
    else:
        print(f"Frozen: {summary.frozen_matches} of {summary.fixtures} open matches in the next "
              f"7 days ({summary.new_lines} new lines).")
    for reason in summary.skipped:
        print(f"  no prediction: {reason}")
    print(f"Report card so far: {summary.settled_matches} frozen matches have a result, "
          f"{summary.waiting_matches} are still to be played.")
    if summary.ok:
        record_good_run(paths.reports / HEARTBEAT_FILE, datetime.now(timezone.utc))
    else:
        print("Something did not work today. Check the internet connection and run it again: "
              "uv run fpred daily")
    return 0 if summary.ok else 1


def _tune_counts(conn: sqlite3.Connection, paths: Paths, competition: str, test_seasons: int,
                 tuning_seasons: int, today: date) -> int:
    labels = [season_label(s) for s in last_n_seasons(today, test_seasons + tuning_seasons)]
    tuning_labels, test_labels = labels[:tuning_seasons], labels[tuning_seasons:]
    try:
        result = tune_counts(conn, competition, tuning_labels, test_labels,
                             datetime.now(timezone.utc))
    except ValueError as exc:
        print(f"Can't test the count markets for {competition}: {exc}. "
              "Run: uv run fpred load-history")
        return 1
    save_count_settings(result.settings, paths.count_settings(competition))
    report_path = paths.reports / f"counts_{competition}.md"
    write_count_report(result, report_path)
    print(f"{competition}: count markets judged on {test_labels[0]} to {test_labels[-1]} "
          f"(settings chosen on {tuning_labels[0]} to {tuning_labels[-1]}).")
    for row in result.stats.itertuples():
        print(f"  {row.stat}: {row.verdict} (edge {row.edge:+.4f} +/- {row.edge_se:.4f}, "
              f"shrink {result.settings.shrinks[row.stat]:g})")
    print(f"Full report: {report_path}")
    return 0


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


def _load_euro(conn: sqlite3.Connection, paths: Paths, today: date) -> int:
    env = {**load_env(paths.env_file), **os.environ}
    report = load_cups(conn, RawStore(paths.raw), env, today, datetime.now(timezone.utc),
                       first=HISTORY_START)
    print(f"European cups: {report.results} results stored, {report.fixtures} games in the next week")
    if report.error:
        print(f"Problem: {report.error}")
    return 1 if report.error else 0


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
         fetcher: Fetcher | None = None, today: date | None = None,
         server: Server | None = None, now: datetime | None = None) -> int:
    args = _parser().parse_args(argv)
    setup_logging()
    paths = paths or get_paths()
    paths.ensure()
    conn = connect(paths.db)
    try:
        init_db(conn)
        day = today or datetime.now(timezone.utc).date()
        if args.command == "serve":
            conn.close()  # the pages open their own connections
            return _serve(paths, fetcher or http_get, server or _run_uvicorn, args.port, today)
        if args.command == "daily":
            conn.close()  # the job opens its own connections
            return _daily(paths, fetcher or http_get, day, now)
        if args.command == "load-euro":
            return _load_euro(conn, paths, day)
        codes = competitions_for(getattr(args, "competition", "E0"))
        if args.command == "load-history":
            return max(_load_history(conn, paths, code, args.seasons, fetcher or http_get, day)
                       for code in codes)
        if args.command == "replay":
            return max(_replay(conn, paths, code, args.seasons, day) for code in codes)
        if args.command == "tune":
            return max(_tune(conn, paths, code, args.test_seasons, args.tuning_seasons, day)
                       for code in codes)
        if args.command == "tune-counts":
            return max(_tune_counts(conn, paths, code, args.test_seasons, args.tuning_seasons,
                                    day) for code in codes)
        return _status(conn)
    finally:
        conn.close()
