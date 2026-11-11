import pytest

from fpred.evaluate.report import BEATS, NOT_YET
from fpred.value import VALUE_MARGIN, judge_value


def test_value_is_chance_times_odds_minus_one() -> None:
    assert judge_value(0.60, 2.00, BEATS).edge == pytest.approx(0.20)
    assert judge_value(0.50, 1.80, BEATS).edge == pytest.approx(-0.10)


def test_only_a_tested_market_above_the_margin_is_flagged() -> None:
    flagged = judge_value(0.60, 2.00, BEATS)
    assert flagged.kind == "value" and flagged.flagged and "+20%" in flagged.text


def test_a_small_edge_is_inside_the_margin_and_not_flagged() -> None:
    thin = judge_value(0.50, 2.00 * (1 + VALUE_MARGIN / 2), BEATS)
    assert thin.kind == "thin" and not thin.flagged
    assert "margin" in thin.text
    exactly = judge_value(0.50, 2.00 * (1 + VALUE_MARGIN), BEATS)
    assert not exactly.flagged                     # must be above the margin, not on it


def test_an_untested_market_is_never_flagged_however_big_the_edge() -> None:
    untested = judge_value(0.60, 3.00, NOT_YET)
    assert untested.kind == "untested" and not untested.flagged
    assert "not reliable yet" in untested.text


def test_no_edge_says_no_value() -> None:
    none = judge_value(0.50, 1.80, BEATS)
    assert none.kind == "none" and not none.flagged and "-10%" in none.text


def test_nothing_is_ever_called_certain() -> None:
    for chance, odds, verdict in ((0.99, 5.0, BEATS), (0.6, 2.0, BEATS), (0.6, 3.0, NOT_YET)):
        text = judge_value(chance, odds, verdict).text.lower()
        assert "sure" not in text and "guarantee" not in text and "safe" not in text
