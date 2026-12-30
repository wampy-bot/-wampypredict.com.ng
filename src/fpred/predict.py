"""Predictions for upcoming matches: market chances, honest labels and plain reasons.

The goals model is fitted once per day on matches strictly before that day (point-in-time rule)
with the tuned settings; without usable settings the defaults are used and every market is
labelled "not reliable yet". Where the fixture list has bookmakers' average prices for a match,
its goals markets come from those instead (``fpred.models.market``). Reasons are
templates filled with numbers from those same matches.
"""

from __future__ import annotations

import logging
import math
import sqlite3
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from fpred.db.connection import connect
from fpred.evaluate.counts import CountSettings, count_verdict, load_count_settings
from fpred.evaluate.replay import MIN_TRAINING_MATCHES
from fpred.evaluate.tuning import WINDOW_DAYS, XI, GoalsSettings, load_settings, price_verdict, verdict_for
from fpred.markets.goals_markets import goal_markets, half_markets, top_scores
from fpred.models.calibration import apply_calibrations
from fpred.models.counts import (
    DEFAULT_SHRINK,
    STATS,
    CountDist,
    CountModel,
    fit_counts,
    ladder,
    stat_matches,
    window,
)
from fpred.models.goals import (
    PRIOR_STRENGTH,
    GoalsParams,
    expected_goals,
    first_half_share,
    fit_goals,
    score_grid,
    training_matches,
)
from fpred.models.market import market_params

log = logging.getLogger(__name__)

FORM_GAMES = 5
VENUE_GAMES = 10
H2H_MEETINGS = 6
H2H_FEW = 3
COVERAGE_MIN = 0.9   # a count recorded for fewer of a league's recent matches gets no number


@dataclass(frozen=True)
class Line:
    key: str
    label: str
    chance: float
    verdict: str


@dataclass(frozen=True)
class Card:
    title: str
    lines: tuple[Line, ...]
    why: tuple[str, ...]
    group: str = "goals"    # "counts" for the count markets


@dataclass(frozen=True)
class Meeting:
    match_date: str
    home: str
    away: str
    home_goals: int
    away_goals: int
    competition: str


@dataclass(frozen=True)
class HeadToHead:
    """The last meetings of two teams (newest first), counted from the fixture's home team."""

    home: str
    away: str
    meetings: tuple[Meeting, ...]

    def _wins(self, team: str) -> int:
        return sum(1 for m in self.meetings
                   if (m.home_goals > m.away_goals and m.home == team)
                   or (m.away_goals > m.home_goals and m.away == team))

    @property
    def home_wins(self) -> int:
        return self._wins(self.home)

    @property
    def away_wins(self) -> int:
        return self._wins(self.away)

    @property
    def draws(self) -> int:
        return sum(1 for m in self.meetings if m.home_goals == m.away_goals)

    @property
    def few(self) -> bool:
        return len(self.meetings) < H2H_FEW

    @property
    def summary(self) -> str:
        wins = "win" if self.home_wins == 1 else "wins"
        draws = "draw" if self.draws == 1 else "draws"
        return (f"{self.home} {self.home_wins} {wins}, {self.draws} {draws}, "
                f"{self.away} {self.away_wins}")


def head_to_head(conn: sqlite3.Connection, home: str, away: str, before: date,
                 n: int = H2H_MEETINGS) -> HeadToHead:
    """The two teams' last ``n`` stored meetings before ``before``, in any competition."""
    rows = conn.execute(
        "SELECT m.match_date, h.name, a.name, m.home_goals, m.away_goals, m.competition "
        "FROM matches m JOIN teams h ON h.team_id = m.home_team_id "
        "JOIN teams a ON a.team_id = m.away_team_id "
        "WHERE m.match_date < ? AND ((h.name = ? AND a.name = ?) OR (h.name = ? AND a.name = ?)) "
        "ORDER BY m.match_date DESC, m.match_id DESC LIMIT ?",
        (before.isoformat(), home, away, away, home, n)).fetchall()
    return HeadToHead(home, away, tuple(Meeting(*row) for row in rows))


@dataclass(frozen=True)
class MatchPrediction:
    home: str
    away: str
    cards: tuple[Card, ...]
    little_data: tuple[str, ...]  # teams with fewer than 10 matches behind their rating
    lam: float                    # expected goals, home
    mu: float                     # expected goals, away
    tuned: bool                   # False = no usable tuned settings, defaults were used
    h2h: HeadToHead | None = None


@dataclass(frozen=True)
class VenueStats:
    games: int
    scored: float
    conceded: float
    scored_in: int


@dataclass(frozen=True)
class _DayModel:
    params: GoalsParams
    share: float
    settings: GoalsSettings | None
    training: pd.DataFrame
    counts: dict[str, CountModel]
    count_settings: CountSettings | None
    patchy: dict[str, float] = field(default_factory=dict)   # stat -> share of matches recorded
    absent: tuple[str, ...] = ()                               # stats never recorded


def last_results(matches: pd.DataFrame, team: str, n: int = FORM_GAMES) -> list[str]:
    """The team's last ``n`` results as W/D/L, newest first. ``matches`` is sorted by date."""
    played = matches[(matches["home_team"] == team) | (matches["away_team"] == team)].tail(n)
    results = []
    for row in played.itertuples():
        own, other = ((row.home_goals, row.away_goals) if row.home_team == team
                      else (row.away_goals, row.home_goals))
        results.append("W" if own > other else "D" if own == other else "L")
    return results[::-1]


def venue_stats(matches: pd.DataFrame, team: str, *, home: bool, n: int = VENUE_GAMES) -> VenueStats:
    """Goals per game over the team's last ``n`` home (or away) matches."""
    side, own, other = (("home_team", "home_goals", "away_goals") if home
                        else ("away_team", "away_goals", "home_goals"))
    played = matches[matches[side] == team].tail(n)
    if played.empty:
        return VenueStats(0, 0.0, 0.0, 0)
    return VenueStats(len(played), float(played[own].mean()), float(played[other].mean()),
                      int((played[own] > 0).sum()))


def _form_reason(training: pd.DataFrame, team: str) -> str:
    results = last_results(training, team)
    if not results:
        return f"No past matches stored for {team}."
    return f"{team} last {len(results)}: {' '.join(results)} (newest first)."


def _goals_reason(team: str, stats: VenueStats, where: str) -> str:
    if not stats.games:
        return f"No past {where} matches stored for {team}."
    return (f"{team} {where}, last {stats.games}: scored {stats.scored:.1f} and conceded "
            f"{stats.conceded:.1f} a game.")


def _scoring_reason(team: str, stats: VenueStats, where: str) -> str:
    if not stats.games:
        return f"No past {where} matches stored for {team}."
    return f"{team} scored in {stats.scored_in} of their last {stats.games} {where} games."


_STAT_NOTES: dict[str, str] = {
    "cards": "Counted as yellows plus reds, a red as one card. Bookmakers count cards in "
             "different ways, so check their rule.",
    "saves": "Approximate: saves are taken as shots on target faced minus goals conceded.",
    "reds": "Red cards are rare and hard to predict; this is close to the league's usual rate.",
}
WOODWORK = Card("Woodwork", (), (
    "No number: none of the free data files record shots that hit the post or bar, so the app "
    "can't back a chance for this market.",), "counts")


class _Table:
    """A count's over and under chances for every line, worked out in one go. Asking the
    distribution one line at a time is slow, and a page of count cards asks about 500 times.
    The numbers are the same."""

    _LINES = 81

    def __init__(self, dist: CountDist) -> None:
        frozen, totals = dist._frozen(), np.arange(self._LINES)
        self.mean = dist.mean
        self._over, self._under = frozen.sf(totals), frozen.cdf(totals)

    def over(self, line: float) -> float:
        return float(self._over[math.floor(line)])

    def under(self, line: float) -> float:
        return float(self._under[math.floor(line)])


def recorded_share(stats: pd.DataFrame, stat: str) -> float:
    """The share of these matches whose file records ``stat`` for both teams."""
    home, away = f"home_{stat}", f"away_{stat}"
    if stats.empty or home not in stats or away not in stats:
        return 0.0
    both = pd.to_numeric(stats[home], errors="coerce").notna() \
        & pd.to_numeric(stats[away], errors="coerce").notna()
    return float(both.mean())


def _missing_cards(patchy: dict[str, float], absent: tuple[str, ...]) -> list[Card]:
    """Notes for counts the files lack, so a hidden market is never a silent gap."""
    cards = [Card(STATS[stat][0], (), (
        f"No number: the free data files record {STATS[stat][1]} for only {share:.0%} of this "
        "league's matches in the last 3 years, too few to trust.",), "counts")
        for stat, share in patchy.items()]
    if absent:
        units = ", ".join(STATS[stat][1] for stat in absent)
        cards.append(Card("Not recorded", (), (
            f"No number for {units}: the free data files for this league do not record them.",),
            "counts"))
    return cards


def _rate(value: float) -> str:
    """One decimal, or two for rare things such as red cards."""
    return f"{value:.2f}" if value < 1 else f"{value:.1f}"


def _count_card(model: CountModel, settings: CountSettings | None, home: str,
                away: str) -> Card:
    title, unit = STATS[model.stat]
    dist = _Table(model.dist(home, away))

    def line(direction: str, number: float, chance: float, label: str) -> Line:
        key = f"{model.stat}_{direction}_{number}"
        return Line(key, label, chance, count_verdict(settings, key))

    if model.stat == "reds":
        lines = (line("over", 0.5, dist.over(0.5), "A red card in the match: yes"),
                 line("under", 0.5, dist.under(0.5), "A red card in the match: no"))
    else:
        lines = tuple(
            line(direction, number, chance, f"{direction.capitalize()} {number} {unit}")
            for direction in ("over", "under")
            for _, number, chance in ladder(dist, direction))
    why = []
    for team in (home, away):
        seen = model.teams.get(team)
        if seen is None:
            why.append(f"No past matches with {unit} stored for {team}; the league average is "
                       "used.")
        else:
            why.append(f"{team}: {_rate(seen.made)} {unit} a game, their opponents "
                       f"{_rate(seen.allowed)} ({seen.games} league matches in the last 3 years).")
    if model.stat in _STAT_NOTES:
        why.append(_STAT_NOTES[model.stat])
    why.append(f"The model expects about {_rate(dist.mean)} {unit} in this match; the league "
               f"average is {_rate(model.home_mean + model.away_mean)}.")
    return Card(title, lines, tuple(why), "counts")


class Predictor:
    """Market chances for one match, from models fitted once per day, and again whenever
    the database file changes (the daily job loaded new results)."""

    def __init__(self, db_path: Path, settings_path: Path, competition: str = "E0",
                 count_settings_path: Path | None = None,
                 prices: Callable[[], Mapping] = dict) -> None:
        """``prices()`` gives upcoming matches' odds by (league, date, home, away), then line."""
        self._prices = prices
        self._db_path = db_path
        self._settings_path = settings_path
        self._count_settings_path = count_settings_path
        self._competition = competition
        self._lock = threading.Lock()
        self._day: tuple[date, int] | None = None   # the day and the database file's stamp
        self._model: _DayModel | None = None
        self._past: dict[tuple[date, int], GoalsParams] = {}   # goals-only fits, other days

    def _fit(self, today: date) -> _DayModel:
        settings = load_settings(self._settings_path, self._competition)
        conn = connect(self._db_path)
        try:
            training = training_matches(conn, self._competition, today, WINDOW_DAYS)
            if len(training) < MIN_TRAINING_MATCHES:
                raise ValueError(
                    f"only {len(training)} {self._competition} matches before {today} "
                    f"(need {MIN_TRAINING_MATCHES}). Run: uv run fpred load-history")
            share = first_half_share(conn, self._competition, today, WINDOW_DAYS)
            stats = window(stat_matches(conn, self._competition), today, WINDOW_DAYS)
        finally:
            conn.close()
        strength = settings.prior_strength if settings is not None else PRIOR_STRENGTH
        count_settings = (load_count_settings(self._count_settings_path, self._competition)
                          if self._count_settings_path is not None else None)
        shrinks = count_settings.shrinks if count_settings is not None else {}
        coverage = {stat: recorded_share(stats, stat) for stat in STATS}
        counts = {stat: model for stat in STATS if coverage[stat] >= COVERAGE_MIN
                  and (model := fit_counts(stats, stat, shrinks.get(stat, DEFAULT_SHRINK)))
                  is not None}
        patchy = {stat: share for stat, share in coverage.items()
                  if 0 < share < COVERAGE_MIN}
        absent = tuple(stat for stat, share in coverage.items() if share == 0)
        return _DayModel(fit_goals(training, today, XI, strength), share, settings, training,
                         counts, count_settings, patchy, absent)

    def _model_for(self, today: date) -> _DayModel:
        try:
            stamp = self._db_path.stat().st_mtime_ns
        except OSError:
            stamp = 0
        with self._lock:
            if self._model is None or self._day != (today, stamp):
                self._model = self._fit(today)
                self._day = (today, stamp)
            return self._model

    def _stamp(self) -> int:
        try:
            return self._db_path.stat().st_mtime_ns
        except OSError:
            return 0

    def goals_params(self, as_of: date) -> GoalsParams:
        """The goals model fitted on matches before ``as_of`` (for ratings and form checks).
        Today's comes from the day's model; a few other days are kept once fitted."""
        key = (as_of, self._stamp())
        with self._lock:
            if self._model is not None and self._day == key:
                return self._model.params
            if key in self._past:
                return self._past[key]
        settings = load_settings(self._settings_path, self._competition)
        conn = connect(self._db_path)
        try:
            training = training_matches(conn, self._competition, as_of, WINDOW_DAYS)
        finally:
            conn.close()
        if len(training) < MIN_TRAINING_MATCHES:
            raise ValueError(f"only {len(training)} {self._competition} matches before {as_of}")
        strength = settings.prior_strength if settings is not None else PRIOR_STRENGTH
        params = fit_goals(training, as_of, XI, strength)
        with self._lock:
            if len(self._past) >= 8:
                self._past.pop(next(iter(self._past)))
            return self._past.setdefault(key, params)

    def grid(self, home: str, away: str, today: date) -> np.ndarray:
        """The match's score grid (rows home goals, columns away goals), as of ``today``."""
        params = self._priced(home, away, today) or self._model_for(today).params
        return score_grid(params, home, away)

    def _priced(self, home: str, away: str, today: date) -> GoalsParams | None:
        """The goals parameters behind this match's prices, if the fixture list has them."""
        for (code, day, h, a), prices in self._prices().items():
            if (code, h, a) == (self._competition, home, away) and day >= today.isoformat():
                return market_params(prices, home, away, today)
        return None

    def count_over(self, home: str, away: str, stat: str, line: float,
                   today: date) -> tuple[float, str] | None:
        """The chance that the match total of ``stat`` (say "corners") goes over ``line``, with
        that market's label; None if the count is not modelled or the line is out of range."""
        model = self._model_for(today)
        counts = model.counts.get(stat)
        if counts is None or not 0 <= line < _Table._LINES:
            return None
        chance = _Table(counts.dist(home, away)).over(line)
        return chance, count_verdict(model.count_settings, f"{stat}_over_{line}")

    def predict(self, home: str, away: str, today: date) -> MatchPrediction:
        """Every card for ``home`` v ``away``, using only matches before ``today``."""
        model = self._model_for(today)
        settings, training = model.settings, model.training
        priced = self._priced(home, away, today)
        params = priced or model.params
        grid = score_grid(params, home, away)
        chances = {**goal_markets(grid),
                   **half_markets(params, home, away, model.share)}
        if settings is not None and priced is None:   # they correct the model, not prices
            chances = apply_calibrations(pd.DataFrame([chances]), settings.calibrations).iloc[0].to_dict()
        lam, mu = expected_goals(params, home, away)

        def verdict(key: str) -> str:
            return price_verdict(key) if priced else verdict_for(settings, key)

        def lines(*pairs: tuple[str, str]) -> tuple[Line, ...]:
            return tuple(Line(key, label, float(chances[key]), verdict(key))
                         for key, label in pairs)

        home_stats = venue_stats(training, home, home=True)
        away_stats = venue_stats(training, away, home=False)
        who = "The bookmakers' average prices point to" if priced else "The model expects"
        expected = f"{who} about {lam:.1f} goals for {home} and {mu:.1f} for {away}."
        scores = top_scores(grid, 3)
        cards = (
            Card("Match result", lines(
                ("home", f"{home} win"), ("draw", "Draw"), ("away", f"{away} win"),
                ("1X", f"{home} or draw"), ("12", f"{home} or {away}"), ("X2", f"Draw or {away}"),
            ), (_form_reason(training, home), _form_reason(training, away), expected)),
            Card("Goals", lines(
                ("over_1.5", "Over 1.5 goals"), ("under_1.5", "Under 1.5 goals"),
                ("over_2.5", "Over 2.5 goals"), ("under_2.5", "Under 2.5 goals"),
                ("btts_yes", "Both teams score: yes"), ("btts_no", "Both teams score: no"),
            ), (_goals_reason(home, home_stats, "at home"),
                _goals_reason(away, away_stats, "away"),
                f"{who} about {lam + mu:.1f} goals in all.")),
            Card("Halves", lines(
                ("ht_home", f"Half-time: {home} ahead"), ("ht_draw", "Half-time: level"),
                ("ht_away", f"Half-time: {away} ahead"),
                ("h1_over_1.5", "First half: over 1.5 goals"),
                ("either_half_over_2.5", "3 or more goals in either half: yes"),
                ("no_half_over_2.5", "3 or more goals in either half: no"),
            ), (f"{model.share:.0%} of league goals in the last 3 years came before half-time.",
                f"So about {(lam + mu) * model.share:.1f} goals are expected before the break and "
                f"{(lam + mu) * (1 - model.share):.1f} after it.",
                "Approximate: each half is treated on its own.")),
            Card("Each team to score", lines(
                ("home_over_0.5", f"{home} to score"), ("away_over_0.5", f"{away} to score"),
            ), (_scoring_reason(home, home_stats, "home"),
                _scoring_reason(away, away_stats, "away"))),
            Card("Handicap", lines(
                ("home_ah_-1.5", f"{home} -1.5 (win by 2 or more)"),
                ("home_ah_+1.5", f"{home} +1.5 (not lose by 2 or more)"),
                ("away_ah_-1.5", f"{away} -1.5 (win by 2 or more)"),
                ("away_ah_+1.5", f"{away} +1.5 (not lose by 2 or more)"),
            ), (f"Expected goals: {home} {lam:.1f}, {away} {mu:.1f} "
                f"(a gap of {abs(lam - mu):.1f} to {home if lam >= mu else away}).",)),
            Card("Most likely scores", tuple(
                Line(f"score_{i}-{j}", f"{home} {i}-{j} {away}", chance,
                     verdict(f"score_{i}-{j}"))
                for i, j, chance in scores),
                ("Even the likeliest exact score is usually only around 10 to 15 in 100.",
                 f"These three scores together cover {sum(c for _, _, c in scores):.0%} of the "
                 "chances.")),
            *(_count_card(count_model, model.count_settings, home, away)
              for count_model in model.counts.values()),
            *_missing_cards(model.patchy, model.absent),
            WOODWORK,
        )
        conn = connect(self._db_path)
        try:
            h2h = head_to_head(conn, home, away, today)
        finally:
            conn.close()
        little = tuple(team for team in (home, away) if not model.params.rating(team)[2])
        return MatchPrediction(home, away, cards, little, lam, mu,
                               settings is not None or priced is not None, h2h)
