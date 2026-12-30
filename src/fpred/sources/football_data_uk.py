"""football-data.co.uk: free CSV files of results, match stats and odds.

Kickoff times in these files are UK local time (Europe/London) and are converted to UTC.
"""

from __future__ import annotations

import hashlib
import io
import logging
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

import pandas as pd

from fpred.leagues import LEAGUES
from fpred.sources.base import (
    CANONICAL_MATCH_COLUMNS,
    INT_COLUMNS,
    ODDS_COLUMNS,
    SourceCapabilities,
    SourceError,
)
from fpred.sources.http import Fetcher, http_get
from fpred.sources.raw_store import RawStore

log = logging.getLogger(__name__)

SOURCE_NAME = "football_data_uk"
BASE_URL = "https://www.football-data.co.uk/mmz4281"
UK_TZ = "Europe/London"
FIXTURES_URL = "https://www.football-data.co.uk/fixtures.csv"
FIXTURES_NAME = "fixtures.csv"
FIXTURES_MAX_AGE = timedelta(hours=6)
FIXTURE_COLUMNS = ("competition", "match_date", "kickoff_utc", "home_team", "away_team")
_FIXTURE_REQUIRED = ("Div", "Date", "HomeTeam", "AwayTeam")

# canonical column -> football-data.co.uk column
_COLUMN_MAP: dict[str, str] = {
    "home_team": "HomeTeam",
    "away_team": "AwayTeam",
    "home_goals": "FTHG",
    "away_goals": "FTAG",
    "ht_home_goals": "HTHG",
    "ht_away_goals": "HTAG",
    "home_shots": "HS",
    "away_shots": "AS",
    "home_sot": "HST",
    "away_sot": "AST",
    "home_fouls": "HF",
    "away_fouls": "AF",
    "home_corners": "HC",
    "away_corners": "AC",
    "home_yellows": "HY",
    "away_yellows": "AY",
    "home_reds": "HR",
    "away_reds": "AR",
    "referee": "Referee",
    "home_xg": "HxG",
    "away_xg": "AxG",
}
_FLOAT_COLUMNS = ("home_xg", "away_xg")
_REQUIRED_COLUMNS = ("Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG")

# (market, selection, is_closing) -> column name from 2019-20 on, column name up to 2018-19
_ODDS_COLUMN_MAP: dict[tuple[str, str, bool], tuple[str, str | None]] = {
    ("1X2", "H", False): ("AvgH", "BbAvH"),
    ("1X2", "D", False): ("AvgD", "BbAvD"),
    ("1X2", "A", False): ("AvgA", "BbAvA"),
    ("1X2", "H", True): ("AvgCH", None),
    ("1X2", "D", True): ("AvgCD", None),
    ("1X2", "A", True): ("AvgCA", None),
    ("OU2.5", "over", False): ("Avg>2.5", "BbAv>2.5"),
    ("OU2.5", "under", False): ("Avg<2.5", "BbAv<2.5"),
    ("OU2.5", "over", True): ("AvgC>2.5", None),
    ("OU2.5", "under", True): ("AvgC<2.5", None),
}


def season_code(season_start: int) -> str:
    """2025 -> "2526", the code used in football-data.co.uk URLs."""
    return f"{season_start % 100:02d}{(season_start + 1) % 100:02d}"


def season_label(season_start: int) -> str:
    """2025 -> "2025-26"."""
    return f"{season_start}-{(season_start + 1) % 100:02d}"


def current_season_start(today: date) -> int:
    """European seasons start in July or later; before July we are still in last year's season."""
    return today.year if today.month >= 7 else today.year - 1


def match_url(competition: str, season_start: int) -> str:
    return f"{BASE_URL}/{season_code(season_start)}/{competition}.csv"


def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1")  # every byte is defined in latin-1, so this cannot fail


def _parse_dates(raw: pd.Series) -> pd.Series:
    """Dates are dd/mm/yyyy in recent files and dd/mm/yy in older ones."""
    four = pd.to_datetime(raw, format="%d/%m/%Y", errors="coerce")
    two = pd.to_datetime(raw, format="%d/%m/%y", errors="coerce")
    parsed = four.fillna(two)
    bad = raw[parsed.isna()]
    if not bad.empty:
        raise SourceError(f"unreadable dates in football-data.co.uk file: {list(bad.head(3))}")
    return parsed


def _kickoffs_utc(dates: pd.Series, times: pd.Series | None) -> pd.Series:
    """UK local kickoff times -> "YYYY-MM-DDTHH:MM:SSZ", or None where there is no time."""
    if times is None:
        return pd.Series([None] * len(dates), index=dates.index, dtype=object)
    local = pd.to_datetime(
        dates.dt.strftime("%Y-%m-%d") + " " + times.str.strip(),
        format="%Y-%m-%d %H:%M",
        errors="coerce",
    )
    # A time inside the clock-change hour is ambiguous or doesn't exist: store no kickoff time.
    utc = (
        local.dt.tz_localize(UK_TZ, ambiguous="NaT", nonexistent="NaT")
        .dt.tz_convert("UTC")
        .dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    return pd.Series(
        [v if isinstance(v, str) else None for v in utc], index=dates.index, dtype=object
    )


def _read_frame(content: bytes) -> pd.DataFrame:
    """The file as text columns, checked to be a match file, with blank rows dropped."""
    try:
        raw = pd.read_csv(io.StringIO(_decode(content)), dtype=str)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise SourceError(f"not a football-data.co.uk match file: {exc}") from exc
    missing = [c for c in _REQUIRED_COLUMNS if c not in raw.columns]
    if missing:
        raise SourceError(f"not a football-data.co.uk match file (missing columns: {missing})")
    raw = raw[raw["HomeTeam"].notna() & raw["HomeTeam"].str.strip().ne("")]
    return raw.reset_index(drop=True)


def parse_odds_csv(content: bytes, competition: str, season_start: int) -> pd.DataFrame:
    """Average bookmaker odds (1X2 and over/under 2.5, pre-match and closing) as ``ODDS_COLUMNS``.

    Prices that are missing, not numbers, or 1.0 or below are left out.
    """
    raw = _read_frame(content)
    dates = _parse_dates(raw["Date"]).dt.strftime("%Y-%m-%d")
    home, away = raw["HomeTeam"].str.strip(), raw["AwayTeam"].str.strip()
    frames = []
    for (market, selection, closing), names in _ODDS_COLUMN_MAP.items():
        column = next((n for n in names if n is not None and n in raw.columns), None)
        if column is None:
            continue
        price = pd.to_numeric(raw[column], errors="coerce")
        ok = price.notna() & (price > 1.0)
        frames.append(pd.DataFrame({
            "competition": competition, "season": season_label(season_start),
            "match_date": dates[ok], "home_team": home[ok], "away_team": away[ok],
            "bookmaker": "market_avg", "market": market, "selection": selection,
            "is_closing": closing, "price": price[ok].astype(float),
        }))
    if not frames:
        return pd.DataFrame(columns=list(ODDS_COLUMNS))
    return pd.concat(frames, ignore_index=True)[list(ODDS_COLUMNS)]


def parse_matches_csv(content: bytes, competition: str, season_start: int) -> pd.DataFrame:
    """Turn one football-data.co.uk season file into the canonical match table."""
    raw = _read_frame(content)
    dates = _parse_dates(raw["Date"])
    out: dict[str, pd.Series] = {
        "competition": pd.Series([competition] * len(raw), dtype=object),
        "season": pd.Series([season_label(season_start)] * len(raw), dtype=object),
        "match_date": dates.dt.strftime("%Y-%m-%d").astype(object),
        "kickoff_utc": _kickoffs_utc(dates, raw["Time"] if "Time" in raw else None),
    }
    for column, source_column in _COLUMN_MAP.items():
        values = raw[source_column] if source_column in raw else pd.Series([None] * len(raw))
        if column in INT_COLUMNS:
            numbers = pd.to_numeric(values, errors="coerce")
            if (numbers.dropna() % 1 != 0).any():
                raise SourceError(f"column {source_column} has values that are not whole numbers")
            out[column] = numbers.astype("Int64")
        elif column in _FLOAT_COLUMNS:
            out[column] = pd.to_numeric(values, errors="coerce").astype(float)
        else:
            out[column] = values.str.strip().astype(object) if values.notna().any() else values
    return pd.DataFrame({c: out[c].reset_index(drop=True) for c in CANONICAL_MATCH_COLUMNS})


def parse_fixtures_csv(content: bytes, competitions: str | Iterable[str]) -> pd.DataFrame:
    """Upcoming matches for one or more divisions from the site's ``fixtures.csv``."""
    wanted = {competitions} if isinstance(competitions, str) else set(competitions)
    try:
        raw = pd.read_csv(io.StringIO(_decode(content)), dtype=str)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise SourceError(f"not a football-data.co.uk fixtures file: {exc}") from exc
    missing = [c for c in _FIXTURE_REQUIRED if c not in raw.columns]
    if missing:
        raise SourceError(f"not a football-data.co.uk fixtures file (missing columns: {missing})")
    raw = raw[raw["Div"].str.strip().isin(wanted) & raw["HomeTeam"].notna()
              & raw["AwayTeam"].notna()].reset_index(drop=True)
    if raw.empty:
        return pd.DataFrame(columns=list(FIXTURE_COLUMNS))
    dates = _parse_dates(raw["Date"])
    return pd.DataFrame({
        "competition": raw["Div"].str.strip().astype(object),
        "match_date": dates.dt.strftime("%Y-%m-%d").astype(object),
        "kickoff_utc": _kickoffs_utc(dates, raw["Time"] if "Time" in raw else None),
        "home_team": raw["HomeTeam"].str.strip().astype(object),
        "away_team": raw["AwayTeam"].str.strip().astype(object),
    })[list(FIXTURE_COLUMNS)]


_FIXTURE_ODDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("home", ("AvgH", "B365H")), ("draw", ("AvgD", "B365D")), ("away", ("AvgA", "B365A")),
    ("over_2.5", ("Avg>2.5", "B365>2.5")), ("under_2.5", ("Avg<2.5", "B365<2.5")),
)


@lru_cache(maxsize=4)  # one page asks for the same stored file once per match
def _stored_fixture_odds(content: bytes, competitions: str | tuple[str, ...]):
    return parse_fixture_odds(content, competitions)


def parse_fixture_odds(content: bytes, competitions: str | Iterable[str]
                       ) -> dict[tuple[str, str, str, str], dict[str, float]]:
    """Bookmaker odds listed with the upcoming matches, by (division, date, home, away) and
    then by line key. The market average is used, or Bet365 where there is no average; a match
    or a line with no usable price is left out."""
    wanted = {competitions} if isinstance(competitions, str) else set(competitions)
    try:
        raw = pd.read_csv(io.StringIO(_decode(content)), dtype=str)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise SourceError(f"not a football-data.co.uk fixtures file: {exc}") from exc
    if any(c not in raw.columns for c in _FIXTURE_REQUIRED):
        raise SourceError("not a football-data.co.uk fixtures file")
    raw = raw[raw["Div"].str.strip().isin(wanted) & raw["HomeTeam"].notna()
              & raw["AwayTeam"].notna()].reset_index(drop=True)
    if raw.empty:
        return {}
    days = _parse_dates(raw["Date"]).dt.strftime("%Y-%m-%d")
    out: dict[tuple[str, str, str, str], dict[str, float]] = {}
    for i, row in raw.iterrows():
        prices: dict[str, float] = {}
        for key, columns in _FIXTURE_ODDS:
            for column in columns:
                value = pd.to_numeric(row.get(column), errors="coerce")
                if pd.notna(value) and value > 1.0:
                    prices[key] = float(value)
                    break
        if prices:
            out[(row["Div"].strip(), days[i], row["HomeTeam"].strip(),
                 row["AwayTeam"].strip())] = prices
    return out


def parse_fixture_referees(content: bytes, competitions: str | Iterable[str]
                           ) -> dict[tuple[str, str, str, str], str]:
    """The referee named for upcoming matches, by (division, date, home, away). Most rows name
    none until shortly before the game; those are left out."""
    wanted = {competitions} if isinstance(competitions, str) else set(competitions)
    try:
        raw = pd.read_csv(io.StringIO(_decode(content)), dtype=str)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise SourceError(f"not a football-data.co.uk fixtures file: {exc}") from exc
    if "Referee" not in raw.columns or any(c not in raw.columns for c in _FIXTURE_REQUIRED):
        return {}
    raw = raw[raw["Div"].str.strip().isin(wanted) & raw["HomeTeam"].notna()
              & raw["AwayTeam"].notna() & raw["Referee"].notna()].reset_index(drop=True)
    raw = raw[raw["Referee"].str.strip() != ""].reset_index(drop=True)
    if raw.empty:
        return {}
    days = _parse_dates(raw["Date"]).dt.strftime("%Y-%m-%d")
    return {(row["Div"].strip(), days[i], row["HomeTeam"].strip(), row["AwayTeam"].strip()):
            row["Referee"].strip() for i, row in raw.iterrows()}


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class FootballDataUK:
    """Adapter for football-data.co.uk season files.

    Past seasons are downloaded once and then read from the raw store; the current season
    is downloaded again on every call because the site keeps adding results to it.
    """

    capabilities = SourceCapabilities(
        name=SOURCE_NAME,
        competitions=tuple(LEAGUES),
        stats=CANONICAL_MATCH_COLUMNS[CANONICAL_MATCH_COLUMNS.index("home_goals") :],
        needs_key=False,
    )

    def __init__(
        self,
        raw_store: RawStore,
        fetcher: Fetcher = http_get,
        today: Callable[[], date] = _utc_today,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._raw = raw_store
        self._fetch = fetcher
        self._today = today
        self._now = now

    def _stored_copy(self, name: str, competition: str, season_start: int) -> pd.DataFrame | None:
        """The stored season if it is final, unchanged and readable; otherwise ``None``.

        A copy saved while its season was still running misses later results. A copy whose
        SHA-256 no longer matches its sidecar was edited or damaged. Either way, download again.
        """
        record = self._raw.meta(SOURCE_NAME, name)
        if record is None or not self._raw.has(SOURCE_NAME, name):
            return None
        downloaded = datetime.strptime(record.downloaded_at_utc, "%Y-%m-%dT%H:%M:%SZ").date()
        if current_season_start(downloaded) <= season_start:
            return None
        content = self._raw.read(SOURCE_NAME, name)
        if hashlib.sha256(content).hexdigest() != record.sha256:
            log.warning("stored %s was changed since download; downloading again", record.path)
            return None
        try:
            return parse_matches_csv(content, competition, season_start)
        except SourceError as exc:
            log.warning("stored %s is unreadable (%s); downloading again", record.path, exc)
            return None

    def fetch_matches(self, competition: str, season_start: int) -> pd.DataFrame:
        name = f"{competition}_{season_code(season_start)}.csv"
        is_current = season_start >= current_season_start(self._today())
        stored = None if is_current else self._stored_copy(name, competition, season_start)
        if stored is not None:
            log.info("using stored %s", name)
            return stored
        url = match_url(competition, season_start)
        content = self._fetch(url)
        matches = parse_matches_csv(content, competition, season_start)  # store only readable files
        self._raw.save(SOURCE_NAME, name, content, url, self._now())
        log.info("downloaded %s (%d bytes)", url, len(content))
        return matches

    def _stored_fixtures(self, competition: str | Iterable[str]) -> pd.DataFrame | None:
        if not self._raw.has(SOURCE_NAME, FIXTURES_NAME):
            return None
        try:
            return parse_fixtures_csv(self._raw.read(SOURCE_NAME, FIXTURES_NAME), competition)
        except SourceError as exc:
            log.warning("stored %s is unreadable (%s)", FIXTURES_NAME, exc)
            return None

    def fixture_odds(self, competition: str | Iterable[str]
                     ) -> dict[tuple[str, str, str, str], dict[str, float]]:
        """Bookmaker odds from the stored fixtures file (never a download); empty if none."""
        if not self._raw.has(SOURCE_NAME, FIXTURES_NAME):
            return {}
        try:
            return _stored_fixture_odds(
                self._raw.read(SOURCE_NAME, FIXTURES_NAME),
                competition if isinstance(competition, str) else tuple(competition))
        except SourceError as exc:
            log.warning("stored %s has no readable odds (%s)", FIXTURES_NAME, exc)
            return {}

    def fixture_referees(self, competition: str | Iterable[str]
                         ) -> dict[tuple[str, str, str, str], str]:
        """Referees named in the stored fixtures file (never a download); empty if none."""
        if not self._raw.has(SOURCE_NAME, FIXTURES_NAME):
            return {}
        try:
            return parse_fixture_referees(self._raw.read(SOURCE_NAME, FIXTURES_NAME),
                                          competition)
        except SourceError as exc:
            log.warning("stored %s has no readable referees (%s)", FIXTURES_NAME, exc)
            return {}

    def fetch_fixtures(self, competition: str | Iterable[str],
                       max_age: timedelta = FIXTURES_MAX_AGE) -> pd.DataFrame:
        """Upcoming matches. The stored file is reused while younger than ``max_age`` (6 hours
        for the pages; the daily job passes 0 to always ask again), then downloaded again.

        If the download fails and an older copy is stored, that copy is used (with a warning).
        """
        record = self._raw.meta(SOURCE_NAME, FIXTURES_NAME)
        if record is not None:
            saved = datetime.strptime(record.downloaded_at_utc, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc)
            if self._now() - saved < max_age:
                stored = self._stored_fixtures(competition)
                if stored is not None:
                    return stored
        try:
            content = self._fetch(FIXTURES_URL)
            fixtures = parse_fixtures_csv(content, competition)  # store only readable files
        except SourceError as exc:
            stored = self._stored_fixtures(competition)
            if stored is None:
                raise
            log.warning("could not refresh fixtures (%s); using the stored copy", exc)
            return stored
        self._raw.save(SOURCE_NAME, FIXTURES_NAME, content, FIXTURES_URL, self._now())
        log.info("downloaded %s (%d bytes)", FIXTURES_URL, len(content))
        return fixtures

    def fetch_odds(self, competition: str, season_start: int) -> pd.DataFrame:
        """Odds from the season file stored by ``fetch_matches`` (nothing is downloaded)."""
        name = f"{competition}_{season_code(season_start)}.csv"
        if not self._raw.has(SOURCE_NAME, name):
            raise SourceError(f"no stored file {name}; load the matches first")
        return parse_odds_csv(self._raw.read(SOURCE_NAME, name), competition, season_start)
