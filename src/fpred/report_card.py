"""The report card for the one-month test (spec section 6).

Everything here is worked out from frozen predictions (the last copy issued before each kickoff),
what the owner typed, and the stored results. Nothing is saved, so a corrected result corrects the
card. Rows are plain mappings (database rows or dicts) with the column names of ``data/owner.db``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from fpred.settle import MatchKey, Result, settle
from fpred.value import judge_value

FEW = 30            # fewer settled lines than this is too few to judge anything
_PICKS = ("1", "X", "2")
_KEYS = ("home", "draw", "away")


def match_of(row: Mapping) -> MatchKey:
    return (row["competition"], row["match_date"], row["home"], row["away"])


@dataclass(frozen=True)
class Bucket:
    label: str        # "60-70%"
    lines: int
    won: int
    said: float       # average chance the app gave
    happened: float   # share that came true


@dataclass(frozen=True)
class MarketCalibration:
    market: str
    verdict: str      # the label most of its lines carried
    settled: int
    buckets: tuple[Bucket, ...]

    @property
    def few(self) -> bool:
        return self.settled < FEW


def calibration(frozen_rows: Iterable[Mapping],
                results: Mapping[MatchKey, Result]) -> list[MarketCalibration]:
    """Per market: when the app said about X%, how often did it happen?"""
    grouped: dict[str, dict[int, list[tuple[float, bool]]]] = {}
    verdicts: dict[str, dict[str, int]] = {}
    for row in frozen_rows:
        result = results.get(match_of(row))
        won = settle(row["key"], result) if result is not None else None
        if won is None:
            continue
        chance = float(row["chance"])
        bucket = min(int(chance * 10), 9)
        grouped.setdefault(row["market"], {}).setdefault(bucket, []).append((chance, won))
        counts = verdicts.setdefault(row["market"], {})
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    out = []
    for market, buckets in grouped.items():
        made = tuple(
            Bucket(f"{b * 10}-{b * 10 + 10}%", len(items), sum(won for _, won in items),
                   sum(c for c, _ in items) / len(items),
                   sum(won for _, won in items) / len(items))
            for b, items in sorted(buckets.items()))
        out.append(MarketCalibration(market, max(verdicts[market], key=verdicts[market].get),
                                     sum(b.lines for b in made), made))
    return out


@dataclass(frozen=True)
class Versus:
    matches: int = 0            # played, with both a frozen prediction and a Forebet entry
    model_hits: int = 0
    forebet_hits: int = 0
    with_chances: int = 0       # of those, where Forebet's three chances were typed
    model_brier: float | None = None
    forebet_brier: float | None = None
    waiting: int = 0
    no_prediction: int = 0

    @property
    def few(self) -> bool:
        return self.matches < FEW


def _brier(chances: tuple[float, float, float], outcome: int) -> float:
    return sum((p - (1.0 if i == outcome else 0.0)) ** 2 for i, p in enumerate(chances))


def versus_forebet(frozen_rows: Iterable[Mapping], forebets: Iterable[Mapping],
                   results: Mapping[MatchKey, Result]) -> Versus:
    """The model's likeliest result against Forebet's pick, on the same played matches."""
    ours: dict[MatchKey, dict[str, float]] = {}
    for row in frozen_rows:
        if row["key"] in _KEYS:
            ours.setdefault(match_of(row), {})[row["key"]] = float(row["chance"])
    matches = model_hits = forebet_hits = waiting = no_prediction = 0
    model_brier: list[float] = []
    forebet_brier: list[float] = []
    for entry in forebets:
        match = match_of(entry)
        chances = ours.get(match, {})
        if len(chances) < 3:
            no_prediction += 1
            continue
        result = results.get(match)
        if result is None:
            waiting += 1
            continue
        outcome = (0 if result.home_goals > result.away_goals
                   else 1 if result.home_goals == result.away_goals else 2)
        model = tuple(chances[k] for k in _KEYS)
        matches += 1
        model_hits += max(range(3), key=lambda i: model[i]) == outcome
        forebet_hits += entry["pick"] == _PICKS[outcome]
        theirs = (entry["p_home"], entry["p_draw"], entry["p_away"])
        if all(p is not None for p in theirs):
            total = sum(theirs) or 1.0
            model_brier.append(_brier(model, outcome))
            forebet_brier.append(_brier(tuple(p / total for p in theirs), outcome))
    return Versus(
        matches, model_hits, forebet_hits, len(model_brier),
        sum(model_brier) / len(model_brier) if model_brier else None,
        sum(forebet_brier) / len(forebet_brier) if forebet_brier else None,
        waiting, no_prediction)


@dataclass(frozen=True)
class Call:
    match: MatchKey
    label: str
    chance: float
    owner_right: bool | None    # None = not settled yet


@dataclass(frozen=True)
class Disagreements:
    calls: tuple[Call, ...] = ()
    settled: int = 0
    owner_right: int = 0
    waiting: int = 0

    @property
    def model_right(self) -> int:
        return self.settled - self.owner_right


def disagree_score(flags: Iterable[Mapping], results: Mapping[MatchKey, Result]) -> Disagreements:
    """A flag says "I think the model is on the wrong side of this line". The owner was right
    when the model leaned yes (50% or more) and it didn't happen, or leaned no and it did."""
    calls = []
    for flag in flags:
        result = results.get(match_of(flag))
        won = settle(flag["key"], result) if result is not None else None
        chance = float(flag["chance"])
        calls.append(Call(match_of(flag), flag["label"], chance,
                          None if won is None else won != (chance >= 0.5)))
    settled = [c for c in calls if c.owner_right is not None]
    return Disagreements(tuple(calls), len(settled), sum(c.owner_right for c in settled),
                         len(calls) - len(settled))


@dataclass(frozen=True)
class Bet:
    match: MatchKey
    label: str
    odds: float
    chance: float
    profit: float | None        # None = not settled yet


@dataclass(frozen=True)
class Profit:
    picks: tuple[Bet, ...] = field(default_factory=tuple)
    bets: int = 0               # settled flagged picks
    won: int = 0
    profit: float = 0.0         # units, at 1 unit a pick
    waiting: int = 0
    typed: int = 0              # every line with typed odds
    not_flagged: int = 0


def pretend_profit(typed_rows: Iterable[Mapping], results: Mapping[MatchKey, Result]) -> Profit:
    """1 pretend unit on every line the app flagged as value, at the odds the owner typed and
    the chance shown when they typed them. No real money."""
    rows = list(typed_rows)
    picks = []
    for row in rows:
        if not judge_value(float(row["chance"]), float(row["odds"]), row["verdict"]).flagged:
            continue
        result = results.get(match_of(row))
        won = settle(row["key"], result) if result is not None else None
        profit = None if won is None else (float(row["odds"]) - 1 if won else -1.0)
        picks.append(Bet(match_of(row), row["label"], float(row["odds"]), float(row["chance"]),
                         profit))
    settled = [b for b in picks if b.profit is not None]
    return Profit(tuple(picks), len(settled), sum(1 for b in settled if b.profit > 0),
                  sum(b.profit for b in settled), len(picks) - len(settled), len(rows),
                  len(rows) - len(picks))


FOREBET_MARKETS: dict[str, str] = {
    "ou25": "Over or under 2.5 goals",
    "btts": "Both teams to score",
    "corners": "Corners",
}


@dataclass(frozen=True)
class MarketVersus:
    market: str
    title: str
    matches: int = 0             # played, with a Forebet pick and an app chance
    app_hits: int = 0
    forebet_hits: int = 0
    differed: int = 0            # of those, where the app and Forebet took opposite sides
    app_when_differed: int = 0
    waiting: int = 0             # no result yet (or, for corners, no corner count stored)
    no_view: int = 0             # the app had no chance for it when the pick was typed
    verdict: str = ""            # the label most of the app's chances carried

    @property
    def few(self) -> bool:
        return self.matches < FEW

    @property
    def forebet_when_differed(self) -> int:
        return self.differed - self.app_when_differed


def _yes_key(pick: Mapping) -> str:
    if pick["market"] == "ou25":
        return "over_2.5"
    if pick["market"] == "btts":
        return "btts_yes"
    return f"corners_over_{float(pick['line'])}"


def versus_markets(picks: Iterable[Mapping],
                   results: Mapping[MatchKey, Result]) -> list[MarketVersus]:
    """Forebet's typed over/under 2.5, both-teams-to-score and corners picks against the side
    this app leaned to (50% or more = over, or yes) when each pick was typed. One entry per
    market that has any pick, in the order of ``FOREBET_MARKETS``."""
    grouped: dict[str, list[Mapping]] = {}
    for pick in picks:
        if pick["market"] in FOREBET_MARKETS:
            grouped.setdefault(pick["market"], []).append(pick)
    out = []
    for market, title in FOREBET_MARKETS.items():
        if market not in grouped:
            continue
        matches = app_hits = forebet_hits = differed = app_differed = waiting = no_view = 0
        verdicts: dict[str, int] = {}
        for pick in grouped[market]:
            if pick["app_chance"] is None:
                no_view += 1
                continue
            result = results.get(match_of(pick))
            happened = settle(_yes_key(pick), result) if result is not None else None
            if happened is None:
                waiting += 1
                continue
            app_yes = float(pick["app_chance"]) >= 0.5
            forebet_yes = pick["side"] in ("over", "yes")
            matches += 1
            app_hits += app_yes == happened
            forebet_hits += forebet_yes == happened
            if app_yes != forebet_yes:
                differed += 1
                app_differed += app_yes == happened
            verdicts[pick["verdict"]] = verdicts.get(pick["verdict"], 0) + 1
        out.append(MarketVersus(market, title, matches, app_hits, forebet_hits, differed,
                                app_differed, waiting, no_view,
                                max(verdicts, key=verdicts.get) if verdicts else ""))
    return out
