"""Quick slip (spec 10.6): the app picks one line per match in the style the owner chose.

It only chooses; every line keeps its own chance and label, and the page shows the real chance
that the whole slip wins. A slip built here is no better than the lines in it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from fpred.models.counts import STATS
from fpred.value import judge_value

STYLES: dict[str, str] = {
    "confident": "Most confident",
    "value": "Best value",
    "mix": "Mix",
    "bankers": "From my bankers",
}
MARKETS: tuple[str, ...] = ("Match result", "Goals", "Halves", "Each team to score", "Handicap",
                            *(title for title, _ in STATS.values()))
DEFAULT_MARKETS: tuple[str, ...] = ("Match result", "Goals")
MAX_GAMES = 15
DEFAULT_GAMES = 4
TOO_SHORT = 0.90   # a line above this pays next to nothing, so the app does not pick it


@dataclass(frozen=True)
class Candidate:
    competition: str
    match_date: str
    kickoff_utc: str | None
    home: str
    away: str
    market: str
    key: str
    label: str
    chance: float
    verdict: str
    little_data: bool = False
    odds: float | None = None      # bookmaker odds, where the fixture list gives them

    @property
    def match(self) -> tuple[str, str, str, str]:
        return (self.competition, self.match_date, self.home, self.away)

    @property
    def edge(self) -> float | None:
        """Value (chance x odds - 1) if the app would flag this line, else None."""
        if self.odds is None:
            return None
        value = judge_value(self.chance, self.odds, self.verdict)
        return value.edge if value.flagged else None


@dataclass(frozen=True)
class QuickSlip:
    picks: tuple[Candidate, ...]
    asked: int
    notes: tuple[str, ...] = field(default_factory=tuple)


def _order(candidate: Candidate) -> tuple[str, str, str, str]:
    return (candidate.match_date, candidate.competition, candidate.home, candidate.key)


def _best_per_match(candidates: Iterable[Candidate], by_value: bool) -> list[Candidate]:
    """Each match's best line, best match first."""
    best: dict[tuple[str, str, str, str], Candidate] = {}

    def score(c: Candidate) -> float:
        return (c.edge or 0.0) if by_value else c.chance

    for c in sorted(candidates, key=_order):
        if by_value and c.edge is None:
            continue
        if c.match not in best or score(c) > score(best[c.match]):
            best[c.match] = c
    return sorted(best.values(), key=lambda c: (-score(c), _order(c)))


def quick_slip(candidates: Iterable[Candidate], games: int, style: str,
               bankers: Iterable[Candidate] = ()) -> QuickSlip:
    """Up to ``games`` matches, one line each (pinned bankers keep all their lines)."""
    games = max(1, min(int(games), MAX_GAMES))
    style = style if style in STYLES else "confident"
    usable = [c for c in candidates if c.chance <= TOO_SHORT]
    confident = _best_per_match(usable, by_value=False)
    value = _best_per_match(usable, by_value=True)
    chosen: list[Candidate] = []
    used: set[tuple[str, str, str, str]] = set()
    notes: list[str] = []

    def take(queue: list[Candidate]) -> bool:
        for c in queue:
            if c.match not in used:
                chosen.append(c)
                used.add(c.match)
                return True
        return False

    if style == "bankers":
        kept = sorted(bankers, key=_order)
        chosen.extend(kept)
        used.update(c.match for c in kept)
        if not kept:
            notes.append("You have no pinned lines for these games, so this is the most "
                         "confident slip. Pin a line on the Slip page to start from it.")
    if style == "value":
        while len(used) < games and take(value):
            pass
    elif style == "mix":
        turn = 0
        while len(used) < games:
            first, second = (value, confident) if turn % 2 == 0 else (confident, value)
            if not (take(first) or take(second)):
                break
            turn += 1
    else:
        while len(used) < games and take(confident):
            pass
    if len(used) < games:
        why = ("only lines flagged as value are taken (a tested market, bookmaker odds in the "
               "fixture list, and more than the margin in hand)" if style == "value"
               else "there are no more games with a line in the markets you chose")
        notes.append(f"Only {len(used)} of the {games} games you asked for: {why}.")
    return QuickSlip(tuple(chosen), games, tuple(notes))
