"""Frozen predictions, typed odds and settings in the owner's database (step 5)."""

from datetime import date, datetime, timezone

from fpred.db.owner import (
    connect_owner,
    forget_odds,
    freeze,
    frozen,
    get_setting,
    record_odds,
    set_setting,
    typed_odds,
)
from fpred.evaluate.report import BEATS, NOT_YET
from fpred.predict import Card, Line, MatchPrediction

KICKOFF = "2026-11-21T15:00:00Z"
MATCH = ("E0", "2026-11-21", "Arsenal", "Chelsea")


def prediction(home_chance=0.5, extra_key="corners_over_8.5") -> MatchPrediction:
    cards = (Card("Match result", (Line("home", "Arsenal win", home_chance, BEATS),
                                   Line("draw", "Draw", 0.3, BEATS)), ("why",)),
             Card("Corners", (Line(extra_key, "Over corners", 0.74, NOT_YET),), ("why",),
                  "counts"),
             Card("Woodwork", (), ("no number",), "counts"))
    return MatchPrediction("Arsenal", "Chelsea", cards, ("Chelsea",), 1.5, 1.0, True)


def at(day: int, hour: int = 8) -> datetime:
    return datetime(2026, 11, day, hour, 0, tzinfo=timezone.utc)


def issue(conn, day: int, hour: int = 8, **kwargs) -> int:
    return freeze(conn, "E0", "2026-11-21", KICKOFF, prediction(**kwargs), date(2026, 11, day),
                  at(day, hour))


def test_a_prediction_is_frozen_once_a_day_and_never_edited(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    assert issue(conn, 17, home_chance=0.50) == 3            # three lines stored
    assert issue(conn, 17, hour=20, home_chance=0.99) == 0   # same day: nothing changes
    rows = {r["key"]: r for r in frozen(conn)}
    assert rows["home"]["chance"] == 0.50
    assert rows["home"]["issued_utc"] == "2026-11-17T08:00:00Z"
    assert rows["home"]["market"] == "Match result" and rows["home"]["verdict"] == BEATS
    assert rows["corners_over_8.5"]["market"] == "Corners"
    assert rows["home"]["little_data"] == 1
    assert (rows["home"]["competition"], rows["home"]["match_date"], rows["home"]["home"],
            rows["home"]["away"]) == MATCH
    conn.close()


def test_a_later_run_the_same_day_adds_no_lines_even_when_the_lines_changed(tmp_path) -> None:
    """New results between two runs can move a ladder line (8.5 corners -> 9.5). The day's
    copy must stay the first run's, whole: never a mix of two predictions."""
    conn = connect_owner(tmp_path / "owner.db")
    assert issue(conn, 17, extra_key="corners_over_8.5") == 3
    assert issue(conn, 17, hour=12, extra_key="corners_over_9.5") == 0
    keys = sorted(r["key"] for r in conn.execute("SELECT key FROM predictions"))
    assert keys == ["corners_over_8.5", "draw", "home"]
    assert issue(conn, 18, extra_key="corners_over_9.5") == 3     # the next day is a new copy
    conn.close()


def test_the_last_issue_before_kickoff_is_the_one_that_counts(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    issue(conn, 17, home_chance=0.50, extra_key="corners_over_8.5")
    issue(conn, 20, home_chance=0.55, extra_key="corners_over_9.5")
    issue(conn, 21, hour=16, home_chance=0.90)     # an hour after kickoff: never used
    issue(conn, 22, home_chance=0.95)              # the day after: never used
    rows = {r["key"]: r for r in frozen(conn)}
    assert rows["home"]["chance"] == 0.55
    # the ladder line changed between issues; only the last issue's lines are kept together
    assert "corners_over_9.5" in rows and "corners_over_8.5" not in rows
    conn.close()


def test_a_match_day_issue_before_kickoff_counts(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    issue(conn, 20, home_chance=0.55)
    issue(conn, 21, hour=9, home_chance=0.60)
    assert {r["key"]: r["chance"] for r in frozen(conn)}["home"] == 0.60
    conn.close()


def test_without_a_kickoff_time_the_match_day_issue_counts(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    freeze(conn, "E0", "2026-11-21", None, prediction(0.6), date(2026, 11, 21), at(21, 22))
    freeze(conn, "E0", "2026-11-21", None, prediction(0.9), date(2026, 11, 22), at(22))
    assert {r["key"]: r["chance"] for r in frozen(conn)}["home"] == 0.6
    conn.close()


def test_typed_odds_keep_the_chance_shown_when_they_were_typed(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    record_odds(conn, *MATCH, KICKOFF, "home", "Arsenal win", 2.10, 0.55, BEATS, at(18))
    record_odds(conn, *MATCH, KICKOFF, "home", "Arsenal win", 2.30, 0.57, BEATS, at(19))  # retyped
    record_odds(conn, *MATCH, KICKOFF, "draw", "Draw", 3.40, 0.28, BEATS, at(19))
    rows = {r["key"]: r for r in typed_odds(conn)}
    assert (rows["home"]["odds"], rows["home"]["chance"]) == (2.30, 0.57)
    assert rows["home"]["typed_utc"] == "2026-11-19T08:00:00Z"
    forget_odds(conn, *MATCH, "draw")
    assert [r["key"] for r in typed_odds(conn)] == ["home"]
    conn.close()


def test_settings_are_remembered(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    assert get_setting(conn, "daily_last_run") is None
    set_setting(conn, "daily_last_run", "2026-11-21T08:00:00Z")
    set_setting(conn, "daily_last_run", "2026-11-22T08:00:00Z")
    conn.close()
    assert get_setting(connect_owner(tmp_path / "owner.db"), "daily_last_run") == "2026-11-22T08:00:00Z"
