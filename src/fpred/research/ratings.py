"""Team ratings from the goals model (spec 10.7, step 8b part 8).

The model gives each team an attack and a defence number. Here they are turned into goals a
game against an average team of the same league, at a ground halfway between home and away:
attack = goals scored, defence = goals let in (lower is better), overall = the difference.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from fpred.models.goals import GoalsParams

STEADY = 0.05     # a change in overall rating this small gets no up or down arrow


@dataclass(frozen=True)
class TeamRating:
    team: str
    attack: float      # goals scored a game against an average team
    defence: float     # goals let in a game against an average team
    overall: float     # attack - defence
    change: float | None   # overall now minus overall four weeks ago
    known: bool        # False: fewer than 10 matches behind the rating

    @property
    def arrow(self) -> str:
        if self.change is None:
            return ""
        return "up" if self.change > STEADY else "down" if self.change < -STEADY else "steady"


def _goals(params: GoalsParams, teams: Sequence[str]) -> dict[str, tuple[float, float, bool]]:
    ratings = {team: params.rating(team) for team in teams}
    mean_attack = sum(r[0] for r in ratings.values()) / len(ratings)
    mean_defence = sum(r[1] for r in ratings.values()) / len(ratings)
    half_home = params.home / 2
    return {team: (math.exp(attack + mean_defence + half_home),
                   math.exp(mean_attack + defence + half_home), known)
            for team, (attack, defence, known) in ratings.items()}


def team_ratings(now: GoalsParams, before: GoalsParams | None,
                 teams: Sequence[str]) -> list[TeamRating]:
    """``teams`` (this season's league) ranked by overall rating, best first."""
    teams = list(teams)
    if not teams:
        return []
    current = _goals(now, teams)
    earlier = _goals(before, teams) if before is not None else {}
    out = []
    for team, (attack, defence, known) in current.items():
        change = None
        if team in earlier:
            change = (attack - defence) - (earlier[team][0] - earlier[team][1])
        out.append(TeamRating(team, attack, defence, attack - defence, change, known))
    out.sort(key=lambda r: (-r.overall, r.team))
    return out
