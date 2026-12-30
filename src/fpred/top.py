"""Top 10 (spec 10.7, step 8b part 9): for each tested market, the next 7 days' most confident
picks. A match's pick is its likeliest line in that market; it counts only where the market is
"tested: beats guessing" in that league, and a pick above the Quick slip's 90% cap is left out
(it pays next to nothing) rather than swapped for a less likely line.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from fpred.evaluate.report import BEATS
from fpred.predict import Card, Line, MatchPrediction
from fpred.quick import TOO_SHORT
from fpred.settle import MatchKey, Result, settle

TOP_N = 10
MARKETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "result": ("Match result", ("home", "draw", "away")),
    "goals": ("Over or under 2.5 goals", ("over_2.5", "under_2.5")),
    "btts": ("Both teams to score", ("btts_yes", "btts_no")),
    # every corners line of the match (over or under 8.5, 9.5, ...): keys are matched by prefix
    "corners": ("Corners", ("corners_over_", "corners_under_")),
}
# the markets the Top 10 page lists (the owner swapped both-teams-to-score for corners)
TOP_MARKETS = {m: MARKETS[m] for m in ("result", "goals", "corners")}
# the front page's strongest picks keep their original three markets
DAY_BEST_MARKETS = ("result", "goals", "btts")
# a market with many lines: its pick is the likeliest tested line at or under the cap,
# since the likeliest line overall (say over 3.5 corners) is nearly always above it
LADDER = {"corners"}
# markets the owner wants shown even where they are "not reliable yet" (each such pick is
# marked, and tested picks come first)
SHOW_UNTESTED = {"corners"}


def _in_market(market: str, key: str) -> bool:
    keys = MARKETS[market][1]
    return key.startswith(keys) if market in LADDER else key in keys


@dataclass(frozen=True)
class TopPick:
    competition: str
    match_date: str
    time: str
    home: str
    away: str
    key: str
    label: str
    chance: float
    tested: bool = True    # False: shown although the market is "not reliable yet" here
    why: str = ""


@dataclass(frozen=True)
class TopList:
    picks: tuple[TopPick, ...] = field(default_factory=tuple)
    untested: int = 0      # matches where this market is "not reliable yet"
    too_short: int = 0     # matches whose pick was above the cap


def top_picks(games: Iterable[tuple[dict, MatchPrediction]], market: str,
              n: int = TOP_N, cap: float = TOO_SHORT) -> TopList:
    """``games``: (fixture row, prediction) pairs of matches still to be played."""
    picks, untested, too_short = [], 0, 0
    for fixture, prediction in games:
        lines = [line for card in prediction.cards for line in card.lines
                 if _in_market(market, line.key)]
        if not lines:
            continue
        tested = [line for line in lines if line.verdict == BEATS]
        is_tested = bool(tested)
        if not tested:
            untested += 1
            if market not in SHOW_UNTESTED:
                continue
            tested = lines
        if market in LADDER:
            # a line under 50% is not a pick; if none sits between 50% and the cap, the match
            # counts as "above 90%"
            tested = [line for line in tested if 0.5 <= line.chance <= cap] or tested
        best = max(tested, key=lambda line: line.chance)
        if best.chance > cap:
            too_short += 1
            continue
        picks.append(TopPick(fixture["competition"], fixture["match_date"],
                             fixture.get("time", ""), fixture["home_team"],
                             fixture["away_team"], best.key, best.label, best.chance,
                             is_tested, next((card.why[-1] for card in prediction.cards
                                              if best in card.lines and card.why), "")))
    picks.sort(key=lambda p: (not p.tested, -p.chance, p.match_date, p.home))
    return TopList(tuple(picks[:n]), untested, too_short)


DAY_BEST_N = 3


def day_best(games: Iterable[tuple[dict, MatchPrediction]], n: int = DAY_BEST_N,
             cap: float = TOO_SHORT) -> list[TopPick]:
    """The front page's strongest picks: each match's likeliest tested line over the result,
    goals and both-teams-to-score markets (one per match, none above the cap), highest chance first."""
    games = list(games)
    best: dict[tuple[str, str, str], TopPick] = {}
    for market in DAY_BEST_MARKETS:
        for pick in top_picks(games, market, n=len(games), cap=cap).picks:
            match = (pick.competition, pick.home, pick.match_date)
            if match not in best or pick.chance > best[match].chance:
                best[match] = pick
    return sorted(best.values(), key=lambda p: (-p.chance, p.match_date, p.home))[:n]


@dataclass(frozen=True)
class Record:
    won: int
    settled: int
    said: float            # average chance the app gave these picks


def recent_record(frozen_rows: Iterable[Mapping],
                  results: Mapping[MatchKey, Result]) -> Record | None:
    """How each match's strongest tested pick did, from the lines frozen before kickoff.
    None when nothing has a result yet."""
    matches: dict[MatchKey, list[Line]] = {}
    for r in frozen_rows:
        matches.setdefault((r["competition"], r["match_date"], r["home"], r["away"]), []).append(
            Line(r["key"], r["label"], float(r["chance"]), r["verdict"]))
    games = [({"competition": code, "match_date": day, "home_team": home, "away_team": away},
              MatchPrediction(home, away, (Card("", tuple(lines), ()),), (), 0.0, 0.0, True))
             for (code, day, home, away), lines in matches.items()]
    scored = []
    for p in day_best(games, n=len(games)):
        result = results.get((p.competition, p.match_date, p.home, p.away))
        won = settle(p.key, result) if result is not None else None
        if won is not None:
            scored.append((won, p.chance))
    if not scored:
        return None
    return Record(sum(won for won, _ in scored), len(scored),
                  sum(chance for _, chance in scored) / len(scored))
