"""The calculators on the Tools page (spec 10.6).

Plain arithmetic on what the owner types. Only ``kelly_stake`` touches the model: it suggests a
stake for a line the app flags as value, and nothing for any other line.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from fractions import Fraction

from fpred.value import judge_value

KELLY_SHARE = 0.25     # a quarter of the full Kelly stake
STAKE_CAP = 0.02       # never more than this share of the bank on one line
ODDS_KINDS: dict[str, str] = {
    "decimal": "Decimal (2.50)",
    "fractional": "Fractional (3/2)",
    "american": "American (+150)",
    "chance": "Chance in percent (40)",
}


def parse_number(text: object) -> float | None:
    """A typed number, or None. Commas inside a number are not understood."""
    try:
        value = float(str(text).strip())
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def parse_odds_list(text: object) -> list[float]:
    """Decimal odds above 1 from text separated by spaces, commas or semicolons."""
    numbers = (parse_number(part) for part in re.split(r"[\s,;]+", str(text)) if part)
    return [n for n in numbers if n is not None and n > 1.0]


@dataclass(frozen=True)
class Odds:
    decimal: float
    fractional: str
    american: str
    implied: float     # 1 / decimal: the chance the price stands for, bookmaker margin included


def _decimal_from(text: str, kind: str) -> float | None:
    text = text.strip()
    if kind == "decimal":
        return parse_number(text)
    if kind == "fractional":
        top, slash, bottom = text.partition("/")
        up, down = parse_number(top), parse_number(bottom) if slash else 1.0
        if up is None or down is None or up <= 0 or down <= 0:
            return None
        return up / down + 1
    if kind == "american":
        number = parse_number(text)
        if number is None or abs(number) < 100:
            return None
        return number / 100 + 1 if number > 0 else 100 / -number + 1
    if kind == "chance":
        percent = parse_number(text.rstrip("%"))
        if percent is None or not 0 < percent < 100:
            return None
        return 100 / percent
    return None


def convert_odds(text: object, kind: str) -> Odds | None:
    """One price in every form, or None if what was typed makes no sense for ``kind``."""
    decimal = _decimal_from(str(text), kind)
    if decimal is None or decimal <= 1.0:
        return None
    fraction = Fraction(decimal - 1).limit_denominator(100)
    american = (f"+{round((decimal - 1) * 100)}" if decimal >= 2
                else f"-{round(100 / (decimal - 1))}")
    return Odds(decimal, f"{fraction.numerator}/{fraction.denominator}", american, 1 / decimal)


@dataclass(frozen=True)
class Returns:
    total_odds: float
    payout: float      # what comes back, stake included
    profit: float


def returns(stake: float | None, odds: list[float]) -> Returns | None:
    """An accumulator: every price multiplied, all of them must win."""
    if not stake or stake <= 0 or not odds:
        return None
    total = math.prod(odds)
    return Returns(total, stake * total, stake * total - stake)


@dataclass(frozen=True)
class Hedge:
    hedge_stake: float
    payout: float
    profit: float      # the same whichever side wins; negative = a locked-in loss


def hedge(stake: float | None, odds: float | None, hedge_odds: float | None) -> Hedge | None:
    """The stake on the opposite side that pays the same whichever side wins."""
    if not stake or stake <= 0 or not odds or odds <= 1 or not hedge_odds or hedge_odds <= 1:
        return None
    payout = stake * odds
    other = payout / hedge_odds
    return Hedge(other, payout, payout - stake - other)


@dataclass(frozen=True)
class Dutch:
    odds: list[float]
    stakes: list[float]
    payout: float      # what comes back if any one of them wins
    profit: float
    book: float        # the prices' chances added up; 1 or more means a loss whoever wins


def dutch(total: float | None, odds: list[float]) -> Dutch | None:
    """Split ``total`` over several outcomes of one event so each pays the same."""
    if not total or total <= 0 or not odds:
        return None
    book = sum(1 / price for price in odds)
    payout = total / book
    return Dutch(list(odds), [payout / price for price in odds], payout, payout - total, book)


@dataclass(frozen=True)
class Stake:
    amount: float
    share: float       # of the bank
    capped: bool
    reason: str


def kelly_stake(bank: float | None, chance: float, odds: float, verdict: str) -> Stake:
    """A quarter of the Kelly stake, capped, and only for a line flagged as value: a tested
    market with more in hand than the margin for model error. Anything else gets no stake."""
    value = judge_value(chance, odds, verdict)
    if not value.flagged:
        return Stake(0.0, 0.0, False, "No stake suggested. " + value.text)
    if not bank or bank <= 0:
        return Stake(0.0, 0.0, False, "Type your bank above to see a stake.")
    full = (chance * odds - 1) / (odds - 1)
    share = min(full * KELLY_SHARE, STAKE_CAP)
    capped = full * KELLY_SHARE > STAKE_CAP
    reason = (f"Capped at {STAKE_CAP:.0%} of the bank." if capped
              else f"A quarter of the Kelly stake ({share:.1%} of the bank).")
    return Stake(bank * share, share, capped, reason)
