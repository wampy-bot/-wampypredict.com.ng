import pytest

from fpred.evaluate.report import BEATS, NOT_YET
from fpred.report_card import (
    FEW,
    calibration,
    disagree_score,
    pretend_profit,
    versus_forebet,
)
from fpred.settle import Result

A = ("E0", "2026-11-21", "Arsenal", "Chelsea")     # 2-1
B = ("E0", "2026-11-21", "Everton", "Fulham")      # 0-0
C = ("E0", "2026-11-28", "Leeds", "Hull")          # not played yet
RESULTS = {A: Result(2, 1, 1, 1, {"corners": 11}), B: Result(0, 0)}


def line(match, key, chance, market="Match result", verdict=BEATS) -> dict:
    return {"competition": match[0], "match_date": match[1], "home": match[2], "away": match[3],
            "market": market, "key": key, "label": f"{key} label", "chance": chance,
            "verdict": verdict}


def one_x_two(match, home, draw, away) -> list[dict]:
    return [line(match, "home", home), line(match, "draw", draw), line(match, "away", away)]


def test_calibration_groups_settled_lines_by_what_the_app_said() -> None:
    rows = [line(A, "home", 0.62), line(B, "home", 0.68), line(A, "draw", 0.22),
            line(C, "home", 0.65),                                   # not played: left out
            line(A, "corners_over_10.5", 0.74, "Corners", NOT_YET),
            line(B, "corners_over_10.5", 0.71, "Corners", NOT_YET)]  # no corner count: left out
    by_market = {m.market: m for m in calibration(rows, RESULTS)}
    result = by_market["Match result"]
    assert result.settled == 3 and result.verdict == BEATS
    sixties = next(b for b in result.buckets if b.label == "60-70%")
    assert (sixties.lines, sixties.won) == (2, 1)
    assert sixties.said == pytest.approx(0.65) and sixties.happened == pytest.approx(0.5)
    twenties = next(b for b in result.buckets if b.label == "20-30%")
    assert (twenties.lines, twenties.won) == (1, 0)
    corners = by_market["Corners"]
    assert corners.settled == 1 and corners.verdict == NOT_YET and corners.few
    assert FEW > 3


def test_calibration_is_empty_before_anything_is_settled() -> None:
    assert calibration([line(C, "home", 0.65)], RESULTS) == []


def test_forebet_and_the_model_are_scored_on_the_same_matches() -> None:
    rows = one_x_two(A, 0.5, 0.3, 0.2) + one_x_two(B, 0.5, 0.3, 0.2) + one_x_two(C, 0.6, 0.2, 0.2)
    forebets = [
        {"competition": A[0], "match_date": A[1], "home": A[2], "away": A[3], "pick": "1",
         "p_home": 0.6, "p_draw": 0.25, "p_away": 0.15},
        {"competition": B[0], "match_date": B[1], "home": B[2], "away": B[3], "pick": "X",
         "p_home": None, "p_draw": None, "p_away": None},
        {"competition": C[0], "match_date": C[1], "home": C[2], "away": C[3], "pick": "1",
         "p_home": None, "p_draw": None, "p_away": None},          # not played yet
    ]
    versus = versus_forebet(rows, forebets, RESULTS)
    assert versus.matches == 2 and versus.waiting == 1
    assert versus.model_hits == 1          # home both times: right for A, wrong for B
    assert versus.forebet_hits == 2        # 1 for A, X for B
    assert versus.with_chances == 1        # Brier only where Forebet's three chances were typed
    assert versus.model_brier == pytest.approx(0.5**2 + 0.3**2 + 0.2**2)
    assert versus.forebet_brier == pytest.approx(0.4**2 + 0.25**2 + 0.15**2)


def test_a_forebet_entry_without_a_frozen_prediction_is_not_compared() -> None:
    forebets = [{"competition": A[0], "match_date": A[1], "home": A[2], "away": A[3],
                 "pick": "1", "p_home": None, "p_draw": None, "p_away": None}]
    versus = versus_forebet([], forebets, RESULTS)
    assert versus.matches == 0 and versus.no_prediction == 1


def test_disagreeing_is_right_when_the_result_goes_against_the_model() -> None:
    flags = [
        {**line(A, "home", 0.62), },        # model leaned yes, it happened: model right
        {**line(B, "home", 0.68), },        # model leaned yes, it didn't: owner right
        {**line(A, "over_2.5", 0.41), },    # model leaned no, it happened (3 goals): owner right
        {**line(C, "home", 0.65), },        # waiting
    ]
    score = disagree_score(flags, RESULTS)
    assert (score.settled, score.owner_right, score.model_right, score.waiting) == (3, 2, 1, 1)
    assert [c.owner_right for c in score.calls] == [False, True, True, None]


def typed(match, key, odds, chance, verdict=BEATS) -> dict:
    return {**line(match, key, chance, verdict=verdict), "odds": odds}


def test_pretend_profit_stakes_one_unit_on_each_flagged_pick() -> None:
    entries = [
        typed(A, "home", 2.40, 0.50),            # flagged (+20%), won: +1.40
        typed(B, "home", 2.40, 0.50),            # flagged, lost: -1
        typed(A, "draw", 3.00, 0.34),            # +2%: inside the margin, not a bet
        typed(B, "draw", 5.00, 0.40, NOT_YET),   # untested market: not a bet
        typed(C, "home", 2.40, 0.50),            # flagged, waiting
    ]
    profit = pretend_profit(entries, RESULTS)
    assert (profit.bets, profit.won, profit.waiting) == (2, 1, 1)
    assert profit.profit == pytest.approx(0.40)
    assert profit.typed == 5 and profit.not_flagged == 2
    assert [b.profit for b in profit.picks] == [pytest.approx(1.40), -1.0, None]


def test_pretend_profit_with_nothing_typed() -> None:
    profit = pretend_profit([], RESULTS)
    assert (profit.bets, profit.profit, profit.typed) == (0, 0.0, 0)
