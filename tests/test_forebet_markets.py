"""Forebet's other picks (over/under 2.5, both teams to score, corners): storing what the owner
typed and scoring the app against Forebet on the same played matches."""

from datetime import datetime, timezone

import pytest

from fpred.db.owner import (
    connect_owner,
    delete_forebet_pick,
    forebet_picks,
    save_forebet_pick,
)
from fpred.evaluate.report import BEATS, NOT_YET
from fpred.report_card import FEW, versus_markets
from fpred.settle import Result

A = ("E0", "2026-11-21", "Arsenal", "Chelsea")     # 2-1, 11 corners
B = ("E0", "2026-11-21", "Everton", "Fulham")      # 0-0, corners not recorded
C = ("E0", "2026-11-28", "Leeds", "Hull")          # not played yet
RESULTS = {A: Result(2, 1, 1, 1, {"corners": 11}), B: Result(0, 0)}
NOW = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)


def pick(match, market, side, app_chance, line=None, verdict=BEATS) -> dict:
    return {"competition": match[0], "match_date": match[1], "home": match[2], "away": match[3],
            "market": market, "side": side, "line": line, "app_chance": app_chance,
            "verdict": verdict}


# --- storage ---------------------------------------------------------------------------------

def test_a_typed_pick_is_kept_per_match_and_market_and_typing_again_replaces_it(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    save_forebet_pick(conn, *A, "2026-11-21T15:00:00Z", "ou25", "over", None, 0.55, BEATS, NOW)
    save_forebet_pick(conn, *A, "2026-11-21T15:00:00Z", "corners", "under", 9.5, None, NOT_YET, NOW)
    save_forebet_pick(conn, *A, "2026-11-21T15:00:00Z", "ou25", "under", None, 0.57, BEATS, NOW)
    rows = [dict(r) for r in forebet_picks(conn)]
    assert [(r["market"], r["side"], r["line"], r["app_chance"], r["verdict"]) for r in rows] == [
        ("corners", "under", 9.5, None, NOT_YET), ("ou25", "under", None, 0.57, BEATS)]
    assert rows[0]["entered_utc"] == "2026-11-20T09:00:00Z"
    delete_forebet_pick(conn, *A, "ou25")
    delete_forebet_pick(conn, *A, "btts")                  # nothing there: no error
    assert [r["market"] for r in forebet_picks(conn)] == ["corners"]
    conn.close()


# --- scoring ---------------------------------------------------------------------------------

def test_each_market_scores_the_app_and_forebet_on_the_same_played_matches() -> None:
    picks = [
        pick(A, "ou25", "under", 0.60),      # 3 goals: app (over) right, Forebet wrong
        pick(B, "ou25", "under", 0.45),      # 0 goals: both said under, both right
        pick(C, "ou25", "over", 0.70),       # not played
        pick(A, "btts", "yes", 0.40),        # both scored: Forebet right, app (no) wrong
        pick(B, "btts", "no", None),         # the app had no chance to show: left out
    ]
    by_market = {m.market: m for m in versus_markets(picks, RESULTS)}
    goals = by_market["ou25"]
    assert goals.title == "Over or under 2.5 goals"
    assert (goals.matches, goals.app_hits, goals.forebet_hits) == (2, 2, 1)
    assert (goals.differed, goals.app_when_differed, goals.forebet_when_differed) == (1, 1, 0)
    assert goals.waiting == 1 and goals.no_view == 0 and goals.few and goals.verdict == BEATS
    btts = by_market["btts"]
    assert (btts.matches, btts.app_hits, btts.forebet_hits, btts.no_view) == (1, 0, 1, 1)
    assert "corners" not in by_market          # nothing typed for it
    assert FEW > 2


def test_corners_are_scored_at_the_line_forebet_gave() -> None:
    picks = [
        pick(A, "corners", "over", 0.35, line=10.5, verdict=NOT_YET),  # 11: Forebet right
        pick(A, "corners", "under", 0.35, line=10.5, verdict=NOT_YET),  # (same shape, other side)
        pick(B, "corners", "over", 0.62, line=9.5, verdict=NOT_YET),   # no corner count stored
    ]
    over, = versus_markets(picks[:1], RESULTS)
    assert (over.matches, over.app_hits, over.forebet_hits, over.differed) == (1, 0, 1, 1)
    assert over.verdict == NOT_YET
    under, = versus_markets(picks[1:2], RESULTS)
    assert (under.matches, under.app_hits, under.forebet_hits, under.differed) == (1, 0, 0, 0)
    waiting, = versus_markets(picks[2:], RESULTS)
    assert (waiting.matches, waiting.waiting) == (0, 1)


def test_no_picks_no_comparison() -> None:
    assert versus_markets([], RESULTS) == []


def test_the_real_model_gives_a_corner_chance_at_any_half_line() -> None:
    from fpred.models.counts import CountDist
    from fpred.predict import _Table
    table = _Table(CountDist(10.4, None))
    assert table.over(9.5) == pytest.approx(1 - table.under(9.5))
