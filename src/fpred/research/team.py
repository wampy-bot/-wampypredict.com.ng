"""One team's page (spec 10.7, step 8a part 5): form, last results, home and away records,
averages and active streaks, all from this season's stored league games."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from fpred.research.streaks import Streak, active_streaks
from fpred.research.tables import FORM_GAMES, TeamStats, league_table, team_stats

LAST_GAMES = 10
STREAK_MIN = 3


@dataclass(frozen=True)
class Record:
    games: int
    won: int
    drawn: int
    lost: int
    gf: int
    ga: int

    @property
    def points(self) -> int:
        return 3 * self.won + self.drawn


@dataclass(frozen=True)
class TeamSummary:
    competition: str
    team: str
    season: str
    position: int
    form: tuple[str, ...]          # newest first
    last10: list[dict]             # newest first: date, opponent, venue, score, result
    home: Record
    away: Record
    averages: TeamStats
    streaks: list[Streak]          # 3 games or more; overall, home only and away only


def _record(games: pd.DataFrame) -> Record:
    results = games["result"]
    return Record(len(games), int((results == "W").sum()), int((results == "D").sum()),
                  int((results == "L").sum()), int(games["gf"].sum()), int(games["ga"].sum()))


def team_summary(rows: pd.DataFrame, team: str) -> TeamSummary | None:
    """``rows``: one league's team rows for this season, oldest first."""
    mine = rows[rows["team"] == team]
    if mine.empty:
        return None
    position = next(r.position for r in league_table(rows) if r.team == team)
    newest = mine.iloc[::-1]
    last = [{"date": g.match_date, "opponent": g.opponent, "venue": g.venue,
             "score": f"{int(g.gf)}-{int(g.ga)}", "result": g.result}
            for g in newest.head(LAST_GAMES).itertuples()]
    streaks = [s for venue in ("all", "home", "away")
               for s in active_streaks(mine, venue, STREAK_MIN)]
    return TeamSummary(
        str(mine["competition"].iloc[-1]), team, str(mine["season"].iloc[-1]), position,
        tuple(newest["result"].head(FORM_GAMES)), last,
        _record(mine[mine["venue"] == "home"]), _record(mine[mine["venue"] == "away"]),
        team_stats(mine)[0], streaks)
