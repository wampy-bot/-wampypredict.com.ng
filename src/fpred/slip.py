"""The slip: which selections the owner's filters keep, why the others go, and the real chance
that the whole slip wins (spec 10.2 and 10.5).

A pinned selection ("banker") is kept whatever the filters say; that is the owner's choice, not a
claim that it is safe, and it counts in the slip's chance like any other selection.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import numpy as np

from fpred.evaluate.report import NOT_YET
from fpred.markets.goals_markets import market_mask
from fpred.models.counts import STATS

LEVELS: tuple[int, ...] = (0, 60, 75, 80)  # minimum chance per selection, in percent (0 = off)
SIDES: tuple[str, ...] = ("all", "home", "away")
KICKED_OFF = "the match has kicked off"
NO_PREDICTION = "no prediction for this match right now"
_FAIR_NOTE = " (fair odds: no bookmaker odds typed)"


def parse_odds(text: object) -> float | None:
    """Decimal odds from typed text; None unless it is a number above 1."""
    try:
        value = float(str(text).strip())
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 1.0 else None


@dataclass(frozen=True)
class Filters:
    level: int = 0
    odds_min: float | None = None
    odds_max: float | None = None
    side: str = "all"

    @classmethod
    def clean(cls, level: object, odds_min: object, odds_max: object, side: object) -> Filters:
        """Filters from form text; anything that makes no sense becomes "no filter"."""
        try:
            number = int(str(level).strip())
        except ValueError:
            number = 0
        low, high = parse_odds(odds_min), parse_odds(odds_max)
        if low is not None and high is not None and low > high:
            low, high = high, low
        return cls(number if number in LEVELS else 0, low, high, side if side in SIDES else "all")


@dataclass(frozen=True)
class Pick:
    """One selection on the slip with today's chance (None = no prediction available)."""

    item_id: int
    competition: str
    match_date: str
    home: str
    away: str
    key: str
    label: str
    pinned: bool
    book_odds: float | None
    chance: float | None
    verdict: str
    little_data: bool
    kicked_off: bool

    @property
    def match(self) -> tuple[str, str, str, str]:
        return (self.competition, self.match_date, self.home, self.away)


@dataclass(frozen=True)
class Slip:
    kept: list[tuple[Pick, list[str]]]   # a pinned pick lists the filters it would have failed
    removed: list[tuple[Pick, str]]      # each with its plain reason
    not_reliable: int = 0                # kept selections labelled "not reliable yet"
    little_data: int = 0                 # kept selections involving a team with little data


@dataclass(frozen=True)
class SlipTotal:
    chance: float | None                 # None = empty slip
    approximate: bool = False            # some same-match selections were simply multiplied
    impossible: bool = False             # two selections in one match can't both win
    matches: int = 0
    notes: tuple[str, ...] = field(default_factory=tuple)


MAX_CALM_MATCHES = 3        # more matches than this on one slip gets a warning
LONG_SHOT = 0.10            # a whole slip below this chance gets a warning
LIKELY_TO_LOSE = 0.5        # a selection below this is more likely to lose than win


def slip_warnings(total: SlipTotal) -> list[str]:
    """Plain warnings for a slip that is long or unlikely to win (spec: safer slips)."""
    out = []
    if total.matches > MAX_CALM_MATCHES:
        out.append(f"More than {MAX_CALM_MATCHES} matches: this slip has {total.matches} matches. "
                   "Every match you add makes the whole slip much less likely to win.")
    if total.chance is not None and not total.impossible and total.chance < LONG_SHOT:
        out.append("Less than a 1 in 10 chance: by our numbers this slip loses at least 9 times "
                   "out of 10.")
    return out


def side_of(key: str) -> str | None:
    """"home" or "away" for a selection that backs one team, else None."""
    if key in ("home", "1X", "ht_home") or key.startswith("home_"):
        return "home"
    if key in ("away", "X2", "ht_away") or key.startswith("away_"):
        return "away"
    return None


def count_line(key: str) -> tuple[str, str, float] | None:
    """(statistic, "over" or "under", line) for a count-market key such as ``corners_over_8.5``."""
    stat, _, rest = key.partition("_")
    direction, _, number = rest.partition("_")
    if stat not in STATS or direction not in ("over", "under"):
        return None
    try:
        return stat, direction, float(number)
    except ValueError:
        return None


def _failed_filters(pick: Pick, filters: Filters) -> list[str]:
    reasons = []
    chance = pick.chance or 0.0
    if filters.level and chance * 100 < filters.level:
        reasons.append(f"below your {filters.level}% level ({round(chance * 100)}%)")
    low, high = filters.odds_min, filters.odds_max
    if (low is not None or high is not None) and chance > 0:
        typed = pick.book_odds is not None
        odds = pick.book_odds if typed else 1 / chance
        shown = round(odds, 2)
        note = "" if typed else _FAIR_NOTE
        if low is not None and high is not None:
            if not low <= shown <= high:
                reasons.append(f"odds {odds:.2f} outside {low:.2f} to {high:.2f}{note}")
        elif low is not None and shown < low:
            reasons.append(f"odds {odds:.2f} below your minimum {low:.2f}{note}")
        elif high is not None and shown > high:
            reasons.append(f"odds {odds:.2f} above your maximum {high:.2f}{note}")
    if filters.side != "all":
        side = side_of(pick.key)
        if side is None:
            reasons.append(f"no home or away side, and you chose {filters.side} only")
        elif side != filters.side:
            reasons.append(f"{side} side, and you chose {filters.side} only")
    return reasons


def sort_slip(picks: Iterable[Pick], filters: Filters) -> Slip:
    """Split the picks into kept and removed. Pins beat filters, but nothing beats kickoff."""
    kept: list[tuple[Pick, list[str]]] = []
    removed: list[tuple[Pick, str]] = []
    for pick in picks:
        if pick.kicked_off:
            removed.append((pick, KICKED_OFF))
            continue
        if pick.chance is None:
            removed.append((pick, NO_PREDICTION))
            continue
        failed = _failed_filters(pick, filters)
        if failed and not pick.pinned:
            removed.append((pick, failed[0]))
        else:
            kept.append((pick, failed))
    return Slip(kept, removed,
                not_reliable=sum(1 for p, _ in kept if p.verdict == NOT_YET),
                little_data=sum(1 for p, _ in kept if p.little_data))


def slip_total(picks: Iterable[Pick], grid_for: Callable[[Pick], np.ndarray]) -> SlipTotal:
    """The chance that every pick wins.

    Different matches are multiplied (treated as independent). Inside one match:
    - goal-market picks are priced together from that match's score grid;
    - lines on the same count (say two corner lines) are priced exactly from their own chances;
    - everything else is multiplied in, which is only approximate, and the slip says so.
    """
    by_match: dict[tuple[str, str, str, str], list[Pick]] = {}
    for pick in picks:
        by_match.setdefault(pick.match, []).append(pick)
    if not by_match:
        return SlipTotal(None)
    chance, approximate, impossible = 1.0, False, False
    for group in by_match.values():
        if len(group) == 1:
            chance *= group[0].chance or 0.0
            continue
        grid = grid_for(group[0])
        on_grid: list[Pick] = []
        by_stat: dict[str, list[tuple[str, float, float]]] = {}
        factors = 0
        for pick in group:
            counted = count_line(pick.key)
            if counted is not None:
                stat, direction, line = counted
                by_stat.setdefault(stat, []).append((direction, line, pick.chance or 0.0))
            elif market_mask(pick.key, grid.shape) is not None:
                on_grid.append(pick)
            else:
                chance *= pick.chance or 0.0
                factors += 1
        if len(on_grid) == 1:  # a lone goal-market pick keeps its own (possibly calibrated) chance
            chance *= on_grid[0].chance or 0.0
        elif on_grid:
            together = np.ones(grid.shape, dtype=bool)
            for pick in on_grid:
                together &= market_mask(pick.key, grid.shape)
            joint = float(grid[together].sum())
            impossible = impossible or joint == 0.0
            chance *= joint
        factors += bool(on_grid)
        for lines in by_stat.values():
            overs = [(line, c) for direction, line, c in lines if direction == "over"]
            unders = [(line, c) for direction, line, c in lines if direction == "under"]
            joint = min(c for _, c in overs) if overs else 1.0
            if unders:
                lowest_under = min(c for _, c in unders)
                joint = lowest_under if not overs else max(0.0, joint + lowest_under - 1)
                if overs and max(line for line, _ in overs) >= min(line for line, _ in unders):
                    joint, impossible = 0.0, True
            chance *= joint
            factors += 1
        approximate = approximate or factors > 1
    return SlipTotal(chance, approximate, impossible, matches=len(by_match))


def split_slip(picks: Iterable[Pick], parts: int) -> list[list[Pick]]:
    """Deal the slip's matches into ``parts`` smaller slips (never more parts than matches).

    The strongest match goes first and the dealing runs out and back (1, 2, 2, 1), so the parts
    come out about as strong as each other. Lines in the same match stay together.
    """
    by_match: dict[tuple[str, str, str, str], list[Pick]] = {}
    for pick in picks:
        by_match.setdefault(pick.match, []).append(pick)
    groups = sorted(by_match.values(),
                    key=lambda group: -math.prod(p.chance or 0.0 for p in group))
    parts = max(1, min(int(parts), len(groups)))
    out: list[list[Pick]] = [[] for _ in range(parts)] if groups else []
    for n, group in enumerate(groups):
        lap, place = divmod(n, parts)
        out[place if lap % 2 == 0 else parts - 1 - place].extend(group)
    return out


def match_slip_text(text: str, fixtures: Iterable[dict]) -> tuple[list[tuple[dict, str]],
                                                                 list[str]]:
    """Read lines copied from a slip ("Home v Away: Label") against the open fixtures.

    Returns the lines whose match is known, each with its label text, and the lines that fit no
    open fixture. Whether the label is a real line is for the caller to check.
    """
    names = [(f"{f['home_team']} v {f['away_team']}: ".casefold(), f) for f in fixtures]
    found: list[tuple[dict, str]] = []
    unknown: list[str] = []
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        hit = next(((prefix, f) for prefix, f in names if line.casefold().startswith(prefix)),
                   None)
        if hit is None or not line[len(hit[0]):].strip():
            unknown.append(line)
        else:
            found.append((hit[1], line[len(hit[0]):].strip()))
    return found, unknown
