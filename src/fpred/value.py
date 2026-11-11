"""The value check (spec 10.3): value = chance x bookmaker odds - 1, from odds the owner typed.

A line is flagged only when its market is "tested: beats guessing" and the value is above
``VALUE_MARGIN``. The margin covers model error: in replay the bookmakers were more accurate than
this model on every league's match results, so a small edge is far more likely to be the model's
mistake than the bookmaker's. The flag is a prompt to look closer, never a promise; the report
card's pretend profit and loss shows after a month whether the flags were worth anything.
"""

from __future__ import annotations

from dataclasses import dataclass

from fpred.evaluate.report import BEATS

VALUE_MARGIN = 0.10


@dataclass(frozen=True)
class Value:
    edge: float      # chance x odds - 1
    kind: str        # "value", "thin", "untested" or "none"
    text: str

    @property
    def flagged(self) -> bool:
        return self.kind == "value"


def judge_value(chance: float, odds: float, verdict: str) -> Value:
    edge = chance * odds - 1
    shown = f"{edge:+.0%}"
    if edge <= 0:
        return Value(edge, "none", f"No value at these odds ({shown}).")
    if verdict != BEATS:
        return Value(edge, "untested", f"{shown} on paper, but this market is not reliable yet, "
                                       "so it is not counted as value.")
    if round(edge, 9) <= VALUE_MARGIN:
        return Value(edge, "thin", f"{shown}: inside the {VALUE_MARGIN:.0%} margin for model "
                                   "error, so it is not counted as value.")
    return Value(edge, "value", f"Value flag: {shown} if the model's chance is right.")
