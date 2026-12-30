"""Backup fixture sources, so the app never waits on football-data.co.uk alone.

football-data.co.uk stays the main source for results, odds and fixtures. Its fixtures file is
sometimes late (midweek rounds can be missing until the day before), so the daily job also asks
up to four other free sources for the coming week's games:

- football-data.org   (key FOOTBALL_DATA_ORG_KEY): top leagues and the Championship
- OpenLigaDB          (no key): Bundesliga and 2. Bundesliga
- SportAPI            (key SPORTAPI_KEY): every league, including the English and Scottish
                      lower divisions
- apifootball.com     (key APIFOOTBALL_COM_KEY): what its plan allows

Team names differ between sites, and a name is never guessed. Each source's recent results are
matched to the results already stored from football-data.co.uk: same league, a date within a
day, and the same score, with exactly one stored match fitting. When that pins down both teams,
the source's spelling is saved as an alias (``team_aliases``). A game is added only when both of
its teams are known this way, and only if football-data.co.uk does not already list it.

Only the daily job calls these sources. It saves the games it adds in the raw store; the pages
read that stored copy, so viewers never use up a source's daily allowance. A source that fails
is logged and skipped: it never makes the daily run count as failed.
"""

from __future__ import annotations

import io
import json
import logging
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import pandas as pd

from fpred.sources.base import SourceError
from fpred.sources.football_data_uk import FIXTURE_COLUMNS
from fpred.sources.http import USER_AGENT
from fpred.sources.raw_store import RawStore

log = logging.getLogger(__name__)

STORE = "backups"
FIXTURES_NAME = "fixtures.csv"
LOOK_BACK_DAYS = 10      # recent results used to learn team names
LOOK_AHEAD_DAYS = 7
UK = ZoneInfo("Europe/London")

ROW_COLUMNS = (*FIXTURE_COLUMNS, "home_goals", "away_goals")

Getter = Callable[[str, Mapping[str, str]], bytes]


def http_get_json(url: str, headers: Mapping[str, str]) -> bytes:
    """One try; a backup that does not answer is simply skipped until the next run."""
    request = Request(url, headers={"User-Agent": USER_AGENT, **headers})
    try:
        with urlopen(request, timeout=90) as response:
            return response.read()
    except HTTPError as exc:
        raise SourceError(f"HTTP {exc.code}") from exc
    except (URLError, OSError) as exc:
        raise SourceError(f"no answer: {exc}") from exc


def _json(content: bytes):
    try:
        return json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise SourceError(f"not JSON: {exc}") from exc


def _uk_date(kickoff: datetime) -> str:
    return kickoff.astimezone(UK).date().isoformat()


def _stamp(kickoff: datetime) -> str:
    return kickoff.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row(code: str, kickoff: datetime, home: str, away: str,
         home_goals: int | None, away_goals: int | None) -> dict:
    return {"competition": code, "match_date": _uk_date(kickoff), "kickoff_utc": _stamp(kickoff),
            "home_team": home.strip(), "away_team": away.strip(),
            "home_goals": home_goals, "away_goals": away_goals}


def _frame(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=list(ROW_COLUMNS))


def _utc(text: str) -> datetime | None:
    """An ISO time that states its zone, else ``None`` (a kickoff without a zone is not used)."""
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return stamp if stamp.tzinfo is not None else None


# --- football-data.org ---------------------------------------------------------------------

FDORG_LEAGUES = {"PL": "E0", "ELC": "E1", "BL1": "D1", "SA": "I1", "PD": "SP1", "FL1": "F1",
                 "DED": "N1", "PPL": "P1"}
FDORG_UPCOMING = {"SCHEDULED", "TIMED"}


def parse_fdorg(content: bytes) -> pd.DataFrame:
    rows = []
    for m in _json(content).get("matches", []):
        code = FDORG_LEAGUES.get((m.get("competition") or {}).get("code"))
        kickoff = _utc(m.get("utcDate", ""))
        home, away = (m.get("homeTeam") or {}).get("name"), (m.get("awayTeam") or {}).get("name")
        if code is None or kickoff is None or not home or not away:
            continue
        status, full = m.get("status"), (m.get("score") or {}).get("fullTime") or {}
        if status == "FINISHED" and full.get("home") is not None:
            rows.append(_row(code, kickoff, home, away, int(full["home"]), int(full["away"])))
        elif status in FDORG_UPCOMING:
            rows.append(_row(code, kickoff, home, away, None, None))
    return _frame(rows)


# --- OpenLigaDB ----------------------------------------------------------------------------

OPENLIGADB_LEAGUES = {"bl1": "D1", "bl2": "D2"}


def parse_openligadb(content: bytes, code: str) -> pd.DataFrame:
    rows = []
    for m in _json(content):
        kickoff = _utc(m.get("matchDateTimeUTC") or "")
        home, away = (m.get("team1") or {}).get("teamName"), (m.get("team2") or {}).get("teamName")
        if kickoff is None or not home or not away:
            continue
        if m.get("matchIsFinished"):
            final = [r for r in m.get("matchResults") or [] if r.get("resultTypeID") == 2]
            if final:
                rows.append(_row(code, kickoff, home, away,
                                 int(final[0]["pointsTeam1"]), int(final[0]["pointsTeam2"])))
        else:
            rows.append(_row(code, kickoff, home, away, None, None))
    return _frame(rows)


# --- SportAPI ------------------------------------------------------------------------------

SPORTAPI_LEAGUES = {
    ("Premier League", "England"): "E0", ("Championship", "England"): "E1",
    ("League One", "England"): "E2", ("League Two", "England"): "E3",
    ("National League", "England"): "EC",
    ("Scottish Premiership", "Scotland"): "SC0", ("Scottish Championship", "Scotland"): "SC1",
    ("Scottish League One", "Scotland"): "SC2", ("Scottish League Two", "Scotland"): "SC3",
    ("Spanish La Liga", "Spain"): "SP1", ("Spanish La Liga 2", "Spain"): "SP2",
    ("Italian Serie A", "Italy"): "I1", ("Italian Serie B", "Italy"): "I2",
    ("German Bundesliga", "Germany"): "D1", ("German 2. Bundesliga", "Germany"): "D2",
    ("French Ligue 1", "France"): "F1", ("French Ligue 2", "France"): "F2",
    ("Dutch Eredivisie", "Netherlands"): "N1", ("Portuguese Primeira Liga", "Portugal"): "P1",
    ("Belgian Pro League", "Belgium"): "B1", ("Turkish Super Lig", "Turkey"): "T1",
    ("Greek Super League", "Greece"): "G1",
}


def parse_sportapi(content: bytes) -> pd.DataFrame:
    rows = []
    for m in _json(content).get("data", []):
        code = SPORTAPI_LEAGUES.get((m.get("league_name"), m.get("league_zone")))
        kickoff = _utc(m.get("kickoff_utc") or "")
        home, away = m.get("home_team"), m.get("away_team")
        if code is None or kickoff is None or not home or not away:
            continue
        status = m.get("status")
        if status == "FT" and m.get("home_score") is not None:
            rows.append(_row(code, kickoff, home, away, int(m["home_score"]), int(m["away_score"])))
        elif status == "Scheduled":
            rows.append(_row(code, kickoff, home, away, None, None))
    return _frame(rows)


# --- apifootball.com -----------------------------------------------------------------------

APIFOOTBALL_LEAGUES = {
    ("England", "Premier League"): "E0", ("England", "Championship"): "E1",
    ("England", "League One"): "E2", ("England", "League Two"): "E3",
    ("England", "National League"): "EC",
    ("Scotland", "Premiership"): "SC0", ("Scotland", "Championship"): "SC1",
    ("Scotland", "League One"): "SC2", ("Scotland", "League Two"): "SC3",
    ("Spain", "La Liga"): "SP1", ("Spain", "Segunda División"): "SP2",
    ("Italy", "Serie A"): "I1", ("Italy", "Serie B"): "I2",
    ("Germany", "Bundesliga"): "D1", ("Germany", "2. Bundesliga"): "D2",
    ("France", "Ligue 1"): "F1", ("France", "Ligue 2"): "F2",
    ("Netherlands", "Eredivisie"): "N1", ("Portugal", "Primeira Liga"): "P1",
    ("Belgium", "Jupiler Pro League"): "B1", ("Turkey", "Süper Lig"): "T1",
    ("Greece", "Super League 1"): "G1",
}


def check_apifootball_error(data: dict) -> None:
    """Raise unless ``data`` ({"error": ..., "message": ...}) only says there are no games.

    The code can't tell them apart: an unpaid account is a 404 too."""
    message = str(data.get("message") or data)
    if "no event found" not in message.lower():
        raise SourceError(message)


def parse_apifootball(content: bytes) -> pd.DataFrame:
    """Asked for with ``timezone=UTC``, so ``match_date`` and ``match_time`` are UTC."""
    data = _json(content)
    if isinstance(data, dict):
        check_apifootball_error(data)
        return _frame([])
    rows = []
    for m in data:
        league = (m.get("league_name") or "").split(" - ")[0].strip()
        code = APIFOOTBALL_LEAGUES.get(((m.get("country_name") or "").strip(), league))
        home, away = m.get("match_hometeam_name"), m.get("match_awayteam_name")
        try:
            kickoff = datetime.strptime(f"{m.get('match_date')} {m.get('match_time')}",
                                        "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        if code is None or not home or not away:
            continue
        status = (m.get("match_status") or "").strip()
        hg, ag = m.get("match_hometeam_score"), m.get("match_awayteam_score")
        if status == "Finished" and str(hg).isdigit() and str(ag).isdigit():
            rows.append(_row(code, kickoff, home, away, int(hg), int(ag)))
        elif status == "":
            rows.append(_row(code, kickoff, home, away, None, None))
    return _frame(rows)


# --- the sources ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Request_:
    url: str            # what is downloaded
    shown: str          # the same address without the key, for logs and the raw store
    headers: Mapping[str, str]
    name: str           # file name in the raw store


@dataclass(frozen=True)
class Backup:
    name: str
    key_name: str | None
    requests: Callable[[str | None, date], list[Request_]]
    parse: Callable[[Request_, bytes], pd.DataFrame]


def _fdorg_requests(key: str | None, today: date) -> list[Request_]:
    query = urlencode({"dateFrom": (today - timedelta(days=LOOK_BACK_DAYS)).isoformat(),
                       "dateTo": (today - timedelta(days=1)).isoformat(),
                       "competitions": ",".join(FDORG_LEAGUES)})
    ahead = urlencode({"dateFrom": today.isoformat(),
                       "dateTo": (today + timedelta(days=LOOK_AHEAD_DAYS)).isoformat(),
                       "competitions": ",".join(FDORG_LEAGUES)})
    base = "https://api.football-data.org/v4/matches?"
    headers = {"X-Auth-Token": key or ""}
    return [Request_(base + query, base + query, headers, "fdorg_past.json"),
            Request_(base + ahead, base + ahead, headers, "fdorg_ahead.json")]


def _openligadb_requests(key: str | None, today: date) -> list[Request_]:
    season = today.year if today.month >= 7 else today.year - 1
    out = []
    for league in OPENLIGADB_LEAGUES:
        url = f"https://api.openligadb.de/getmatchdata/{league}/{season}"
        out.append(Request_(url, url, {}, f"openligadb_{league}.json"))
    return out


def _sportapi_requests(key: str | None, today: date) -> list[Request_]:
    out = []
    for offset in range(-LOOK_BACK_DAYS, LOOK_AHEAD_DAYS + 1):
        day = (today + timedelta(days=offset)).isoformat()
        url = f"https://sportapi.ai/api/fixtures/date/{day}"
        out.append(Request_(url, url, {"X-Api-Key": key or ""}, f"sportapi_{day}.json"))
    return out


def _apifootball_requests(key: str | None, today: date) -> list[Request_]:
    # this site refuses a range longer than 15 days
    params = {"action": "get_events", "timezone": "UTC",
              "from": (today - timedelta(days=14 - LOOK_AHEAD_DAYS)).isoformat(),
              "to": (today + timedelta(days=LOOK_AHEAD_DAYS)).isoformat()}
    shown = "https://apiv3.apifootball.com/?" + urlencode(params)
    return [Request_(shown + "&" + urlencode({"APIkey": key or ""}), shown, {},
                     "apifootball_events.json")]


SOURCES: tuple[Backup, ...] = (
    Backup("football-data.org", "FOOTBALL_DATA_ORG_KEY", _fdorg_requests,
           lambda r, c: parse_fdorg(c)),
    Backup("openligadb", None, _openligadb_requests,
           lambda r, c: parse_openligadb(c, OPENLIGADB_LEAGUES[r.name[11:14]])),
    Backup("sportapi", "SPORTAPI_KEY", _sportapi_requests, lambda r, c: parse_sportapi(c)),
    Backup("apifootball.com", "APIFOOTBALL_COM_KEY", _apifootball_requests,
           lambda r, c: parse_apifootball(c)),
)


# --- team names ----------------------------------------------------------------------------

def learn_aliases(conn: sqlite3.Connection, source: str, rows: pd.DataFrame) -> int:
    """Save this source's spelling of a team when a finished game pins it down; returns how
    many new spellings were saved. A spelling that points at two different teams is not saved.
    Commits."""
    votes: dict[str, set[int]] = {}
    played = rows[rows["home_goals"].notna()]
    for r in played.to_dict("records"):
        day = date.fromisoformat(r["match_date"])
        found = conn.execute(
            "SELECT home_team_id, away_team_id FROM matches WHERE competition = ? "
            "AND match_date BETWEEN ? AND ? AND home_goals = ? AND away_goals = ?",
            (r["competition"], (day - timedelta(days=1)).isoformat(),
             (day + timedelta(days=1)).isoformat(), int(r["home_goals"]), int(r["away_goals"])),
        ).fetchall()
        if len(found) != 1:
            continue
        votes.setdefault(r["home_team"], set()).add(int(found[0][0]))
        votes.setdefault(r["away_team"], set()).add(int(found[0][1]))
    known = {row[0]: int(row[1]) for row in conn.execute(
        "SELECT alias, team_id FROM team_aliases WHERE source = ?", (source,))}
    taken = set(known.values())
    added = 0
    for name, ids in votes.items():
        if len(ids) != 1 or name in known:
            continue
        team_id = next(iter(ids))
        if team_id in taken:  # another spelling already means this team: leave it to a person
            continue
        conn.execute("INSERT INTO team_aliases (source, alias, team_id) VALUES (?, ?, ?)",
                     (source, name, team_id))
        taken.add(team_id)
        added += 1
    conn.commit()
    return added


def translate(conn: sqlite3.Connection, source: str, rows: pd.DataFrame,
              first: date, last: date) -> pd.DataFrame:
    """Upcoming games from ``first`` to ``last`` with both teams known, renamed to
    football-data.co.uk's spelling."""
    names = {row[0]: row[1] for row in conn.execute(
        "SELECT a.alias, t.name FROM team_aliases a JOIN teams t ON t.team_id = a.team_id "
        "WHERE a.source = ?", (source,))}
    upcoming = rows[rows["home_goals"].isna() & (rows["match_date"] >= first.isoformat())
                    & (rows["match_date"] <= last.isoformat())]
    out = []
    for r in upcoming.to_dict("records"):
        home, away = names.get(r["home_team"]), names.get(r["away_team"])
        if home is None or away is None:
            continue
        out.append({**{c: r[c] for c in FIXTURE_COLUMNS}, "home_team": home, "away_team": away})
    return pd.DataFrame(out, columns=list(FIXTURE_COLUMNS))


def add_missing(base: pd.DataFrame, extra: pd.DataFrame) -> pd.DataFrame:
    """``base`` plus the games of ``extra`` it lacks: a game is the same when league, home and
    away match and the dates are at most a day apart. ``base`` always wins."""
    if extra.empty:
        return base
    seen: dict[tuple[str, str, str], list[date]] = {}
    for r in base.to_dict("records"):
        seen.setdefault((r["competition"], r["home_team"], r["away_team"]), []).append(
            date.fromisoformat(r["match_date"]))
    keep = []
    for r in extra.to_dict("records"):
        key, day = (r["competition"], r["home_team"], r["away_team"]), date.fromisoformat(
            r["match_date"])
        if any(abs((day - d).days) <= 1 for d in seen.get(key, [])):
            continue
        seen.setdefault(key, []).append(day)
        keep.append(r)
    if not keep:
        return base
    added = pd.DataFrame(keep, columns=list(FIXTURE_COLUMNS))
    return pd.concat([base, added], ignore_index=True) if not base.empty else added


# --- the daily refresh and the pages' view -------------------------------------------------

@dataclass
class SourceReport:
    name: str
    games: int = 0           # games this source added that football-data.co.uk lacked
    new_names: int = 0       # team spellings learned this run
    error: str | None = None


def refresh(conn: sqlite3.Connection, raw: RawStore, primary: pd.DataFrame,
            env: Mapping[str, str], today: date, now: datetime,
            get: Getter = http_get_json,
            sources: Iterable[Backup] = SOURCES) -> list[SourceReport]:
    """Ask every backup source, learn names, and store the games football-data.co.uk lacks.

    Never raises for a source's failure: each report says what happened."""
    reports: list[SourceReport] = []
    found = primary[list(FIXTURE_COLUMNS)] if not primary.empty else pd.DataFrame(
        columns=list(FIXTURE_COLUMNS))
    start = len(found)
    for backup in sources:
        report = SourceReport(backup.name)
        reports.append(report)
        key = env.get(backup.key_name, "").strip() if backup.key_name else None
        if backup.key_name and not key:
            report.error = f"no {backup.key_name} in .env"
            continue
        try:
            frames = []
            for request in backup.requests(key, today):
                content = get(request.url, request.headers)
                frames.append(backup.parse(request, content))
                raw.save(STORE, request.name, content, request.shown, now)
            rows = pd.concat(frames, ignore_index=True) if frames else _frame([])
            report.new_names = learn_aliases(conn, backup.name, rows)
            before = len(found)
            found = add_missing(found, translate(
                conn, backup.name, rows, today, today + timedelta(days=LOOK_AHEAD_DAYS)))
            report.games = len(found) - before
        except (SourceError, KeyError, TypeError, ValueError) as exc:
            log.warning("backup %s failed: %s", backup.name, exc)
            report.error = str(exc) or type(exc).__name__
    added = found.iloc[start:]
    raw.save(STORE, FIXTURES_NAME, added.to_csv(index=False).encode(), "merged backups", now)
    return reports


def stored_backups(raw: RawStore) -> pd.DataFrame:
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


class WithBackups:
    """football-data.co.uk with the stored backup games added to its fixtures.

    Everything else (results, odds, referees) comes from football-data.co.uk unchanged."""

    def __init__(self, primary, raw: RawStore, env: Mapping[str, str] | None = None,
                 get: Getter = http_get_json) -> None:
        self._primary = primary
        self._raw = raw
        self._env = env or {}
        self._get = get
        self.capabilities = primary.capabilities

    def __getattr__(self, name: str):
        return getattr(self._primary, name)

    def fetch_odds(self, competition: str, season_start: int) -> pd.DataFrame:
        # spelled out: isinstance(source, OddsSource) does not look through __getattr__
        return self._primary.fetch_odds(competition, season_start)

    def refresh_backups(self, conn: sqlite3.Connection, today: date,
                        now: datetime) -> list[SourceReport]:
        """The daily job's call, after results are loaded (they teach the team names)."""
        empty = pd.DataFrame(columns=list(FIXTURE_COLUMNS))
        return refresh(conn, self._raw, empty, self._env, today, now, self._get)

    def refresh_cups(self, conn: sqlite3.Connection, today: date, now: datetime):
        """The daily job's call for the Champions, Europa and Conference League games."""
        from fpred.sources.european import load_cups  # it imports this module

        return load_cups(conn, self._raw, self._env, today, now,
                         first=today - timedelta(days=LOOK_BACK_DAYS), get=self._get)

    def fetch_fixtures(self, competition: str | Iterable[str], **kwargs) -> pd.DataFrame:
        from fpred.sources.european import stored_cup_fixtures

        wanted = {competition} if isinstance(competition, str) else set(competition)
        cups = stored_cup_fixtures(self._raw)
        cups = cups[cups["competition"].isin(wanted)]
        domestic = [c for c in ([competition] if isinstance(competition, str) else competition)
                    if c in self.capabilities.competitions]
        if not domestic:
            return cups.reset_index(drop=True)
        extra = stored_backups(self._raw)
        extra = extra[extra["competition"].isin(wanted)]
        try:
            base = self._primary.fetch_fixtures(domestic, **kwargs)
        except SourceError:
            if extra.empty:
                raise
            log.warning("football-data.co.uk fixtures unavailable; showing backup games only")
            return pd.concat([extra, cups], ignore_index=True)
        return pd.concat([add_missing(base, extra), cups], ignore_index=True)
