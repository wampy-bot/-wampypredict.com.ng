"""The calculators on the Tools page (spec 10.6): plain arithmetic, no model involved."""

import pytest

from fpred.calc import (
    STAKE_CAP,
    convert_odds,
    dutch,
    hedge,
    kelly_stake,
    parse_odds_list,
    returns,
)
from fpred.evaluate.report import BEATS, NOT_YET


def test_odds_convert_between_decimal_fractional_american_and_chance() -> None:
    odds = convert_odds("2.50", "decimal")
    assert (odds.decimal, odds.fractional, odds.american) == (2.5, "3/2", "+150")
    assert odds.implied == pytest.approx(0.4)
    assert convert_odds("3/2", "fractional").decimal == pytest.approx(2.5)
    assert convert_odds("+150", "american").decimal == pytest.approx(2.5)
    assert convert_odds("-200", "american").decimal == pytest.approx(1.5)
    assert convert_odds("1.50", "decimal").american == "-200"
    assert convert_odds("40", "chance").decimal == pytest.approx(2.5)
    assert convert_odds("40%", "chance").decimal == pytest.approx(2.5)


@pytest.mark.parametrize("text, kind", [
    ("", "decimal"), ("abc", "decimal"), ("1.00", "decimal"), ("0.5", "decimal"),
    ("3/0", "fractional"), ("0/4", "fractional"), ("x/y", "fractional"),
    ("50", "american"), ("0", "american"), ("0", "chance"), ("100", "chance"), ("2.5", "nonsense"),
])
def test_odds_that_make_no_sense_convert_to_nothing(text: str, kind: str) -> None:
    assert convert_odds(text, kind) is None


def test_a_list_of_odds_is_read_from_typed_text_and_nonsense_is_dropped() -> None:
    assert parse_odds_list("1.80, 2.10  3.5;abc 1.0") == [1.8, 2.1, 3.5]
    assert parse_odds_list("") == []


def test_returns_multiply_the_odds_of_an_accumulator() -> None:
    result = returns(10, [2.0, 1.5])
    assert (result.total_odds, result.payout, result.profit) == (3.0, 30.0, 20.0)
    assert returns(10, []) is None and returns(0, [2.0]) is None


def test_a_hedge_gives_the_same_profit_whichever_way_it_goes() -> None:
    result = hedge(10, 4.0, 2.0)       # 10 at 4.00 pays 40; 20 on the other side at 2.00 pays 40
    assert result.hedge_stake == pytest.approx(20.0)
    assert result.profit == pytest.approx(10.0)          # 40 back for 30 staked, either way
    assert hedge(10, 2.0, 1.5).profit < 0                # sometimes a hedge only locks in a loss
    assert hedge(0, 2.0, 2.0) is None


def test_dutching_splits_the_stake_so_every_winner_pays_the_same() -> None:
    result = dutch(100, [2.0, 4.0])
    assert result.stakes == pytest.approx([66.6667, 33.3333], abs=1e-3)
    assert result.payout == pytest.approx(133.333, abs=1e-3)
    assert result.profit == pytest.approx(33.333, abs=1e-3)
    assert dutch(100, [1.5, 1.5, 1.5]).profit < 0        # the prices add up to more than a whole
    assert dutch(100, []) is None and dutch(0, [2.0]) is None


def test_stake_size_is_quarter_kelly() -> None:
    # 60% at 2.00: full Kelly is 20% of the bank, a quarter of that is 5%: above the cap
    capped = kelly_stake(1000, 0.60, 2.00, BEATS)
    assert capped.amount == pytest.approx(1000 * STAKE_CAP) and capped.capped
    # 50% at 2.24: edge 12%, full Kelly 9.7%, a quarter is 2.4%: still capped
    # 40% at 2.80: edge 12%, full Kelly 6.7%, a quarter is 1.67%: under the cap
    small = kelly_stake(1000, 0.40, 2.80, BEATS)
    assert small.amount == pytest.approx(1000 * 0.12 / 1.8 / 4) and not small.capped
    assert small.amount < 1000 * STAKE_CAP


def test_no_stake_for_an_untested_market_a_thin_edge_or_no_edge() -> None:
    untested = kelly_stake(1000, 0.60, 2.00, NOT_YET)
    assert untested.amount == 0 and "not reliable yet" in untested.reason
    assert kelly_stake(1000, 0.50, 2.10, BEATS).amount == 0      # +5%: inside the margin
    assert kelly_stake(1000, 0.50, 1.90, BEATS).amount == 0      # no edge at all
    assert kelly_stake(0, 0.60, 2.00, BEATS).amount == 0         # no bank typed
