"""Champions League, Europa League and Conference League, from apifootball.com (leagues 3, 4, 683).

One source for both cups, so a club has one spelling. Only the main competition is kept: the
league phase (or group stage in older seasons), the knockout play-offs and the knockout rounds.
Qualifying rounds are left out: they bring dozens of one-off clubs and odd spellings.

- Results use the 90-minute score. The site's headline score includes extra time, so for a game
  that went to extra time or penalties we read its full-time field instead.
- The daily job calls this; the pages read the stored copy of the upcoming games, so viewers
  never use up the daily allowance (same rule as ``backups.py``).
- Team names: a club we already know keeps its football-data.co.uk name; a club from a league we
  do not load (Basel, Salzburg ...) is created under the name used here. ``CUP_ALIASES`` is the
  reviewed list of spellings that differ. Never guess a match by similarity: "Red Star" in our
  database is the French club, not Crvena zvezda, and "AEK" is Athens, not Larnaca.
"""

from __future__ import annotations

import io
import json
import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

import pandas as pd

from fpred.db.matches import upsert_matches
from fpred.sources.backups import LOOK_AHEAD_DAYS, _stamp, _uk_date, http_get_json
from fpred.sources.base import CANONICAL_MATCH_COLUMNS, SourceError
from fpred.sources.football_data_uk import FIXTURE_COLUMNS, current_season_start, season_label
from fpred.sources.raw_store import RawStore

log = logging.getLogger(__name__)

CUPS = {"CL": 3, "EL": 4, "ECL": 683}              # our code -> apifootball.com league id
ALIAS_SOURCE = "apifootball.com"       # the same spelling table the domestic backups learn into
STORE = "european"
FIXTURES_NAME = "fixtures.csv"
KEY_NAME = "APIFOOTBALL_COM_KEY"
HISTORY_START = date(2023, 7, 1)       # three seasons: the same window the model trains on
CHUNK_DAYS = 120                       # one request covers about four months for one league
URL = "https://apiv3.apifootball.com/?"

_MAIN_STAGES = re.compile(
    r"^(League Phase|League Stage|Group Stage|Knockout Round Play-offs|1/16-finals|1/8-finals|"
    r"Round of 16|Quarter-finals|Semi-finals|Final)$")
_PLAYED = {"Finished"}
_PLAYED_AFTER_90 = {"After ET", "After Pen."}   # headline score includes extra time
_UPCOMING = {"", "Not Started"}

# apifootball.com spelling -> the name we keep. Reviewed by hand against our team list.
CUP_ALIASES: dict[str, str] = {
    # clubs we already have from their domestic league, under football-data.co.uk's spelling
    "AZ": "AZ Alkmaar", "Athletic Bilbao": "Ath Bilbao", "Atletico Madrid": "Ath Madrid",
    "Borussia Dortmund": "Dortmund", "Brighton & Hove Albion": "Brighton",
    "Club Brugge KV": "Club Brugge", "Inter Milan": "Inter", "Manchester City": "Man City",
    "Manchester United": "Man United", "Newcastle United": "Newcastle", "Real Betis": "Betis",
    "Royale Union SG": "St. Gilloise", "Union Saint-Gilloise": "St. Gilloise",
    "Sporting Braga": "Sp Braga", "Sporting Lisbon": "Sp Lisbon",
    "Tottenham Hotspur": "Tottenham", "West Ham United": "West Ham",
    # one club, several spellings on this site
    "Bodo/Glimt": "Bodo/Glimt", "Bodø / Glimt": "Bodo/Glimt", "Bodø/Glimt": "Bodo/Glimt",
    "D. Zagreb": "Dinamo Zagreb", "Din. Zagreb": "Dinamo Zagreb", "Dinamo Zagreb": "Dinamo Zagreb",
    "Dinamo Kiev": "Dynamo Kyiv", "Dyn. Kyiv": "Dynamo Kyiv", "Dynamo Kyiv": "Dynamo Kyiv",
    "Sabah Baku": "Sabah FC", "Sabah": "Sabah FC", "Sabah FC": "Sabah FC",
    "Malmo FF": "Malmo FF", "Malmö": "Malmo FF", "Malmö FF": "Malmo FF",
    "Shakhtar D": "Shakhtar Donetsk", "Shakhtar Donetsk": "Shakhtar Donetsk",
    "Viktoria Plzen": "Plzen", "Plzeň": "Plzen", "Plzen": "Plzen",
    "København": "FC Copenhagen", "FC Copenhagen": "FC Copenhagen",
    "H Be'er Sheva": "H. Beer Sheva", "H. Beer Sheva": "H. Beer Sheva",
    "Qarabağ": "Qarabag", "Ferencváros": "Ferencvaros", "Jagiellonia Białystok": "Jagiellonia",
    "Levski": "Levski Sofia", "Lech": "Lech Poznan", "Slovan": "Slovan Bratislava",
    "Sturm": "Sturm Graz", "Kairat": "Kairat Almaty", "Maccabi TA": "Maccabi Tel Aviv",
}


@dataclass
class CupReport:
    results: int = 0          # played games written (new or updated)
    fixtures: int = 0         # upcoming games stored
    error: str | None = None


def _digits(value) -> int | None:
    text = str(value).strip() if value is not None else ""
    return int(text) if text.isdigit() else None


def _kickoff(day: str, clock: str | None) -> datetime | None:
    try:
        return datetime.strptime(f"{day} {clock}", "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _stage(league_name: str | None) -> str | None:
    name = league_name or ""
    return name.split(" - ", 1)[1].strip() if " - " in name else None


def parse_cup(content: bytes, code: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(played games as canonical match rows, upcoming games as fixture rows).

    Asked for with ``timezone=UTC``, so ``match_date`` and ``match_time`` are UTC."""
    try:
        data = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise SourceError(f"not JSON: {exc}") from exc
    if isinstance(data, dict):  # an error, or no games: {"error": ..., "message": ...}
        if data.get("error") in (404, "404"):
            data = []
        else:
            raise SourceError(f"apifootball.com said: {data.get('message') or data}")
    played, upcoming = [], []
    for m in data:
        stage = _stage(m.get("league_name"))
        if stage is not None and not _MAIN_STAGES.match(stage):
            continue
        home = (m.get("match_hometeam_name") or "").strip()
        away = (m.get("match_awayteam_name") or "").strip()
        day = m.get("match_date") or ""
        if not home or not away or not day:
            continue
        home, away = CUP_ALIASES.get(home, home), CUP_ALIASES.get(away, away)
        kickoff = _kickoff(day, m.get("match_time"))
        status = (m.get("match_status") or "").strip()
        if status in _UPCOMING and _digits(m.get("match_hometeam_score")) is None:
            upcoming.append({
                "competition": code, "home_team": home, "away_team": away,
                "match_date": _uk_date(kickoff) if kickoff else day,
                "kickoff_utc": _stamp(kickoff) if kickoff else None})
            continue
        if status in _PLAYED:
            hg, ag = _digits(m.get("match_hometeam_score")), _digits(m.get("match_awayteam_score"))
        elif status in _PLAYED_AFTER_90:
            hg = _digits(m.get("match_hometeam_ft_score"))
            ag = _digits(m.get("match_awayteam_ft_score"))
        else:
            continue  # postponed, abandoned, live ...
        if hg is None or ag is None or kickoff is None:
            continue
        local = _uk_date(kickoff)
        row = dict.fromkeys(CANONICAL_MATCH_COLUMNS)
        row.update(
            competition=code, season=season_label(current_season_start(date.fromisoformat(local))),
            match_date=local, kickoff_utc=_stamp(kickoff), home_team=home, away_team=away,
            home_goals=hg, away_goals=ag,
            ht_home_goals=_digits(m.get("match_hometeam_halftime_score")),
            ht_away_goals=_digits(m.get("match_awayteam_halftime_score")))
        played.append(row)
    return (pd.DataFrame(played, columns=list(CANONICAL_MATCH_COLUMNS), dtype=object),
            pd.DataFrame(upcoming, columns=list(FIXTURE_COLUMNS), dtype=object))


def _chunks(first: date, last: date) -> list[tuple[date, date]]:
    out, start = [], first
    while start <= last:
        end = min(start + timedelta(days=CHUNK_DAYS - 1), last)
        out.append((start, end))
        start = end + timedelta(days=1)
    return out


def _known_names(conn: sqlite3.Connection) -> dict[str, str]:
    """Spellings of this site already tied to one of our teams -> that team's name."""
    return {r[0]: r[1] for r in conn.execute(
        "SELECT a.alias, t.name FROM team_aliases a JOIN teams t ON t.team_id = a.team_id "
        "WHERE a.source = ?", (ALIAS_SOURCE,))}


def load_cups(conn: sqlite3.Connection, raw: RawStore, env: Mapping[str, str], today: date,
              now: datetime, *, first: date,
              get: Callable[[str, Mapping[str, str]], bytes] = http_get_json) -> CupReport:
    """Store the cups' results from ``first`` up to today, and keep the next week's games.

    Never raises for a source's failure: the report says what happened."""
    key = (env.get(KEY_NAME) or "").strip()
    report = CupReport()
    if not key:
        report.error = f"no {KEY_NAME} in .env"
        return report
    last = today + timedelta(days=LOOK_AHEAD_DAYS)
    spans = _chunks(first, last)
    errors: list[str] = []
    fixtures = []
    for code, league_id in CUPS.items():
        for a, b in spans:
            params = {"action": "get_events", "league_id": league_id, "timezone": "UTC",
                      "from": a.isoformat(), "to": b.isoformat()}
            shown = URL + urlencode(params)
            try:
                content = get(shown + "&" + urlencode({"APIkey": key}), {})
                played, upcoming = parse_cup(content, code)
            except (SourceError, KeyError, TypeError, ValueError) as exc:
                log.warning("%s games %s to %s: %s", code, a, b, exc)
                errors.append(str(exc) or type(exc).__name__)
                continue
            name = f"{code}_recent.json" if len(spans) == 1 else f"{code}_{a}.json"
            raw.save(STORE, name, content, shown, now)
            if not played.empty:
                written = upsert_matches(conn, played, ALIAS_SOURCE, now)
                report.results += written.inserted + written.updated
            fixtures.append(upcoming)
    if len(errors) < len(CUPS) * len(spans):       # something answered: replace the stored week
        names = _known_names(conn)
        table = pd.concat(fixtures, ignore_index=True)
        table = table[(table["match_date"] >= today.isoformat())
                      & (table["match_date"] <= last.isoformat())].copy()
        for column in ("home_team", "away_team"):
            table[column] = table[column].map(lambda n: names.get(n, n))
        table = table.drop_duplicates(["competition", "match_date", "home_team", "away_team"])
        raw.save(STORE, FIXTURES_NAME, table.to_csv(index=False).encode(), "european games", now)
        report.fixtures = len(table)
    report.error = "; ".join(dict.fromkeys(errors)) or None
    return report


def stored_cup_fixtures(raw: RawStore) -> pd.DataFrame:
    if not raw.has(STORE, FIXTURES_NAME):
        return pd.DataFrame(columns=list(FIXTURE_COLUMNS))
    try:
        table = pd.read_csv(io.BytesIO(raw.read(STORE, FIXTURES_NAME)), dtype=str,
                            keep_default_na=False)
    except (pd.errors.ParserError, pd.errors.EmptyDataError):
        return pd.DataFrame(columns=list(FIXTURE_COLUMNS))
    if list(table.columns) != list(FIXTURE_COLUMNS):
        return pd.DataFrame(columns=list(FIXTURE_COLUMNS))
    return table.astype(object)
