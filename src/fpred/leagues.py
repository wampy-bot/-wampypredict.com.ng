"""The leagues the app covers: football-data.co.uk division code -> the name shown on the page.

The order here is the order on the fixtures page.
"""

from __future__ import annotations

LEAGUES: dict[str, str] = {
    "E0": "England: Premier League",
    "SP1": "Spain: La Liga",
    "I1": "Italy: Serie A",
    "D1": "Germany: Bundesliga",
    "F1": "France: Ligue 1",
    "N1": "Netherlands: Eredivisie",
    "P1": "Portugal: Primeira Liga",
    "E1": "England: Championship",
    "B1": "Belgium: Pro League",
    "T1": "Turkey: Super Lig",
    "G1": "Greece: Super League",
    "SC0": "Scotland: Premiership",
}
