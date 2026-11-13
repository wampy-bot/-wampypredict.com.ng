"""Active streaks: how many of a team's latest league games in a row share something (spec 10.7,
step 8a part 3). Counted back from the newest stored game of this season until it breaks.

A streak is a fact about past games, not a prediction; a run ends as often as it goes on.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from fpred.research.tables import venue_rows

Test = Callable[[np.ndarray, np.ndarray], np.ndarray]

# kind -> (label, test on goals for and against)
STREAKS: dict[str, tuple[str, Test]] = {
    "wins": ("Wins", lambda gf, ga: gf > ga),
    "unbeaten": ("Unbeaten", lambda gf, ga: gf >= ga),
    "no_win": ("Without a win", lambda gf, ga: gf <= ga),
    "losses": ("Losses", lambda gf, ga: gf < ga),
    "btts_yes": ("Both teams scored", lambda gf, ga: (gf > 0) & (ga > 0)),
    "btts_no": ("Not both scored", lambda gf, ga: (gf == 0) | (ga == 0)),
    "over25": ("Over 2.5 goals", lambda gf, ga: gf + ga > 2.5),
    "under25": ("Under 2.5 goals", lambda gf, ga: gf + ga < 2.5),
    "clean_sheets": ("Clean sheets", lambda gf, ga: ga == 0),
    "failed_to_score": ("Failed to score", lambda gf, ga: gf == 0),
    "scored": ("Scored in every game", lambda gf, ga: gf > 0),
}
_ORDER = {kind: n for n, kind in enumerate(STREAKS)}


@dataclass(frozen=True)
class Streak:
    competition: str
    team: str
    kind: str
    label: str
    venue: str       # "all", "home" or "away"
    length: int


def _trailing(mask: np.ndarray) -> int:
    """How many True values end the array."""
    if not len(mask):
        return 0
    backwards = mask[::-1]
    return len(mask) if backwards.all() else int(np.argmin(backwards))


def active_streaks(rows: pd.DataFrame, venue: str = "all", min_length: int = 3,
                   kinds: Iterable[str] | None = None) -> list[Streak]:
    """Every team's active streaks of at least ``min_length`` games, longest first. ``rows`` are
    team rows oldest first (``fpred.research.data.team_rows``)."""
    wanted = [k for k in (kinds or STREAKS) if k in STREAKS]
    out = []
    for (competition, team), mine in venue_rows(rows, venue).groupby(["competition", "team"],
                                                                     sort=True):
        gf, ga = mine["gf"].to_numpy(dtype=float), mine["ga"].to_numpy(dtype=float)
        for kind in wanted:
            label, test = STREAKS[kind]
            length = _trailing(test(gf, ga))
            if length >= max(min_length, 1):
                out.append(Streak(competition, team, kind, label, venue, length))
    out.sort(key=lambda s: (-s.length, _ORDER[s.kind], s.team))
    return out
