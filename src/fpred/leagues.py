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
    # The lower divisions the site also covers (added 2026-11-25 so more games show each day).
    "E2": "England: League One",
    "E3": "England: League Two",
    "EC": "England: National League",
    "D2": "Germany: 2. Bundesliga",
    "I2": "Italy: Serie B",
    "SP2": "Spain: Segunda Division",
    "F2": "France: Ligue 2",
    "SC1": "Scotland: Championship",
    "SC2": "Scotland: League One",
    "SC3": "Scotland: League Two",
}

# European cups: not in LEAGUES, which is the domestic leagues football-data.co.uk covers.
# They have no league pages, only games, so most pages keep iterating LEAGUES.
EURO: dict[str, str] = {
    "CL": "Europe: Champions League",
    "EL": "Europe: Europa League",
    "ECL": "Europe: Conference League",
}
ALL_LEAGUES: dict[str, str] = {**LEAGUES, **EURO}
