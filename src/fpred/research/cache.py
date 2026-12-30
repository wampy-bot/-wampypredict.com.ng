"""Work the league pages' tables out once and reuse them (spec 10.7: keep pages fast).

``ResearchCache.get(today)`` loads the stored results the first time a page needs them on a
given day, and again only after the database file changes (the daily job wrote new results) or
the bookmakers' prices do (kept predictions are made from them).
Each table is then worked out once and kept with ``Research.memo``.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Hashable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import TypeVar

import pandas as pd

from fpred.db.connection import connect
from fpred.research.data import WINDOWS, load_matches, team_rows
from fpred.research.referees import REFEREE_COUNTRY, REFEREE_LEAGUES, RefereeStats, \
    referee_table, summarise, with_referees
from fpred.research.streaks import Streak, active_streaks
from fpred.research.tables import TableRow, TeamStats, league_table, team_stats
from fpred.research.team import TeamSummary, team_summary

T = TypeVar("T")


class Research:
    """The stored results of one day and everything worked out from them."""

    def __init__(self, matches: pd.DataFrame, today: date) -> None:
        self.today = today
        self.matches = matches
        self.rows = team_rows(matches) if not matches.empty else pd.DataFrame(
            columns=["competition", "season", "team", "venue", "match_date"])
        self._memo: dict[Hashable, object] = {}
        self._lock = threading.Lock()

    def memo(self, key: Hashable, work: Callable[[], T]) -> T:
        with self._lock:
            if key in self._memo:
                return self._memo[key]  # type: ignore[return-value]
        value = work()
        with self._lock:
            return self._memo.setdefault(key, value)  # type: ignore[return-value]

    def season(self, competition: str) -> str | None:
        """The season of the league's newest stored match."""
        def work() -> str | None:
            mine = self.matches[self.matches["competition"] == competition] \
                if not self.matches.empty else self.matches
            return None if mine.empty else str(mine["season"].iloc[-1])
        return self.memo(("season", competition), work)

    def season_matches(self, competition: str) -> pd.DataFrame:
        season = self.season(competition)
        if season is None:
            return self.matches.iloc[0:0]
        m = self.matches
        return m[(m["competition"] == competition) & (m["season"] == season)]

    def season_rows(self, competition: str) -> pd.DataFrame:
        def work() -> pd.DataFrame:
            season = self.season(competition)
            r = self.rows
            if season is None:
                return r.iloc[0:0]
            return r[(r["competition"] == competition) & (r["season"] == season)]
        return self.memo(("rows", competition), work)

    def all_season_rows(self, competitions: Sequence[str]) -> pd.DataFrame:
        parts = [self.season_rows(code) for code in competitions]
        parts = [p for p in parts if not p.empty]
        return pd.concat(parts) if parts else self.rows.iloc[0:0]

    def table(self, competition: str, venue: str = "all") -> list[TableRow]:
        return self.memo(("table", competition, venue),
                         lambda: league_table(self.season_rows(competition), venue))

    def stats(self, competitions: Sequence[str], venue: str = "all",
              window: str = "season") -> list[TeamStats]:
        key = ("stats", tuple(competitions), venue, window)
        return self.memo(key, lambda: team_stats(self.all_season_rows(competitions), venue,
                                                 WINDOWS.get(window)))

    def streaks(self, competitions: Sequence[str], venue: str = "all") -> list[Streak]:
        """Every active streak (one game or more) this season; callers keep the long ones."""
        key = ("streaks", tuple(competitions), venue)
        return self.memo(key, lambda: active_streaks(self.all_season_rows(competitions), venue,
                                                     min_length=1))

    def seasons_now(self) -> set[str]:
        return {s for code in REFEREE_LEAGUES if (s := self.season(code)) is not None}

    def referees(self, competitions: Sequence[str] = REFEREE_LEAGUES,
                 window: str = "3y") -> list[RefereeStats]:
        """``window`` "season" = this season only; "3y" = every stored season loaded (about
        three)."""
        seasons = self.seasons_now() if window == "season" else None
        return self.memo(("referees", tuple(competitions), window),
                         lambda: referee_table(self.matches, competitions, seasons))

    def referee(self, name: str, competition: str) -> RefereeStats | None:
        """The referee of that name in the country of ``competition``."""
        country = REFEREE_COUNTRY.get(competition)
        return next((r for r in self.referees() if r.name == name and r.country == country),
                    None)

    def referee_average(self, competition: str) -> RefereeStats | None:
        """Every game of this league in the loaded seasons, as one line."""
        def work() -> RefereeStats | None:
            games = with_referees(self.matches, (competition,))
            return summarise("League average", games) if len(games) else None
        return self.memo(("referee average", competition), work)

    def team(self, competition: str, team: str) -> TeamSummary | None:
        return self.memo(("team", competition, team),
                         lambda: team_summary(self.season_rows(competition), team))


class ResearchCache:
    def __init__(self, db_path: Path, competitions: Sequence[str],
                 prices: Callable[[], Mapping] = dict) -> None:
        self._db_path = db_path
        self._prices = prices
        self._competitions = tuple(competitions)
        self._lock = threading.Lock()
        self._key: tuple[date, int, Mapping] | None = None
        self._research: Research | None = None

    def get(self, today: date) -> Research | None:
        """Today's tables, or None when there is no results database."""
        try:
            stamp = self._db_path.stat().st_mtime_ns
        except OSError:
            return None
        key = (today, stamp, self._prices())
        with self._lock:
            if self._research is None or self._key != key:
                conn = connect(self._db_path)
                try:
                    matches = load_matches(conn, self._competitions, today)
                finally:
                    conn.close()
                self._research = Research(matches, today)
                self._key = key
            return self._research
