# Phase 1: Premier League History Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command downloads 10 Premier League seasons from football-data.co.uk, keeps the raw files untouched, checks them, and loads them into SQLite without duplicates; a second command shows what is loaded.

**Architecture:** A source adapter (the design's plug-in point) turns a raw CSV into one canonical match table. A raw store saves every download byte-for-byte with its time and hash. Quality checks split rows into clean rows and reported issues. An idempotent loader writes clean rows to SQLite, resolving team names through an alias table. A small CLI ties it together.

**Tech Stack:** Python 3.12, uv, pandas, tzdata, sqlite3 (standard library), urllib (standard library), pytest.

**Spec:** `docs/superpowers/specs/2026-11-07-football-predictor-design.md` (sections 7, 8 and build-order step 1)

## Global Constraints

- Windows, Python 3.12, uv. Run everything through `uv run`.
- Timestamps stored in UTC. football-data.co.uk times are UK local time (Europe/London) and must be converted.
- Raw downloads saved untouched under `data/raw/{source}/...` with their download time; the database can be rebuilt from them.
- Loaders are idempotent: one row per (competition, season, kickoff date, home team, away team).
- Teams have one canonical ID plus an alias table. Names that don't match go to an "unmatched names" list; nothing is guessed silently.
- Only sources whose terms allow automated use. Downloads identify the client with User-Agent `fpred/0.1 (personal football predictor)`.
- API keys live in `.env` (none needed in this phase).
- Every module gets pytest tests. Tests never touch the network unless marked `network`.
- Library code logs through `logging`; only `cli.py` prints, and only the user-facing summary.

## Review Focus

1. **No time-zone database on Windows.** Converting "12:30 UK time" needs the `tzdata` package on Windows; without it the parser crashes. Pinned by Task 1's BST/GMT test.
2. **Old seasons use two-digit years and have no Time column** (e.g. `11/08/17`). Expect 2017-08-11 with no kickoff time, not 1917 or 8 November. Pinned by Task 1's old-format test.
3. **Files with a byte-order mark, trailing all-comma rows, or Windows-1252 accented names.** Expect a clean header, blank rows dropped, and "Atlético" read correctly. Pinned by Task 1's encoding tests.
4. **The site is down or refuses one season mid-run.** Expect the other seasons to load, the failure named in the summary, no half-written raw file, and a non-zero exit code. Pinned by Task 2's atomic-write test and Task 5's failure test.
5. **Running the load twice, or after the site corrects a score.** Expect zero new rows the second time and the corrected score updated in place. Pinned by Task 4's tests.

## Prerequisites (before Task 1)

- [ ] Git identity for this repo is set (the owner chooses name and email): `git config user.name "..."` and `git config user.email "..."`, run inside `FOOTBALL-PREDICTOR`.
- [ ] Initial commit on `main` of the existing skeleton, spec and this plan. Then create the branch: `git switch -c phase-1-premier-league-data`.

## File Structure

| File | Responsibility |
|---|---|
| `src/fpred/sources/base.py` | Canonical match columns, `SourceCapabilities`, `SourceError`, `DataSource` protocol |
| `src/fpred/sources/http.py` | `http_get` with User-Agent and timeout; `Fetcher` type |
| `src/fpred/sources/raw_store.py` | Atomic, byte-exact raw file storage with `.meta.json` sidecars |
| `src/fpred/sources/football_data_uk.py` | Season helpers, CSV parser, `FootballDataUK` adapter |
| `src/fpred/db/schema.py` | Schema SQL as a string constant |
| `src/fpred/db/connection.py` | `connect`, `init_db` |
| `src/fpred/db/teams.py` | Team resolution through aliases; unmatched names |
| `src/fpred/db/matches.py` | Idempotent upsert; per-season counts |
| `src/fpred/quality.py` | Row checks producing clean rows plus issues |
| `src/fpred/pipeline.py` | `load_history` orchestration; `last_n_seasons` |
| `src/fpred/logging_setup.py` | `setup_logging` |
| `src/fpred/cli.py` | `fpred load-history`, `fpred status` |

---

### Task 1: Canonical match table and the football-data.co.uk parser

**Files:**
- Modify: `pyproject.toml` (add dependencies)
- Create: `src/fpred/sources/__init__.py`, `src/fpred/sources/base.py`, `src/fpred/sources/football_data_uk.py`
- Test: `tests/__init__.py`, `tests/samples.py` (shared sample files), `tests/sources/__init__.py`, `tests/sources/test_football_data_uk_parse.py`

**Interfaces:**
- Produces (`base.py`):
  - `CANONICAL_MATCH_COLUMNS: tuple[str, ...]` = `("competition", "season", "match_date", "kickoff_utc", "home_team", "away_team", "home_goals", "away_goals", "ht_home_goals", "ht_away_goals", "home_shots", "away_shots", "home_sot", "away_sot", "home_fouls", "away_fouls", "home_corners", "away_corners", "home_yellows", "away_yellows", "home_reds", "away_reds", "referee", "home_xg", "away_xg")`
  - `INT_COLUMNS: tuple[str, ...]`: every column from `home_goals` to `away_reds` (pandas dtype `Int64`, nullable)
  - `@dataclass(frozen=True) class SourceCapabilities: name: str; competitions: tuple[str, ...]; stats: tuple[str, ...]; needs_key: bool`
  - `class SourceError(Exception)`
  - `@runtime_checkable class DataSource(Protocol)`: attribute `capabilities: SourceCapabilities`; method `fetch_matches(self, competition: str, season_start: int) -> pd.DataFrame`
- Produces (`football_data_uk.py`):
  - `SOURCE_NAME = "football_data_uk"`
  - `season_code(season_start: int) -> str` (2025 → `"2526"`)
  - `season_label(season_start: int) -> str` (2025 → `"2025-26"`)
  - `current_season_start(today: date) -> int` (July or later → that year, else year − 1)
  - `match_url(competition: str, season_start: int) -> str` → `https://www.football-data.co.uk/mmz4281/{season_code}/{competition}.csv`
  - `parse_matches_csv(content: bytes, competition: str, season_start: int) -> pd.DataFrame` with exactly `CANONICAL_MATCH_COLUMNS`. `match_date` is the published date as `YYYY-MM-DD` text; `kickoff_utc` is `YYYY-MM-DDTHH:MM:SSZ` text or `None` when the file has no Time.

Column mapping: `Date→match_date, Time→kickoff_utc, HomeTeam→home_team, AwayTeam→away_team, FTHG/FTAG→home_goals/away_goals, HTHG/HTAG→ht_*, HS/AS→*_shots, HST/AST→*_sot, HF/AF→*_fouls, HC/AC→*_corners, HY/AY→*_yellows, HR/AR→*_reds, Referee→referee, HxG/AxG→*_xg`. Missing source columns become nulls; extra columns (odds) are ignored.

- [ ] **Step 1: Add dependencies**

Run: `uv add pandas tzdata`
Expected: both appear under `dependencies` in `pyproject.toml`.

- [ ] **Step 2: Write the shared samples and the failing tests**

`tests/samples.py` (empty `tests/__init__.py` and `tests/sources/__init__.py` alongside):
```python
NEW = (
    "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HTHG,HTAG,HTR,Referee,HxG,AxG,"
    "HS,AS,HST,AST,HF,AF,HC,AC,HY,AY,HR,AR,B365H,B365D,B365A\n"
    "E0,16/08/2026,12:30,Arsenal,Chelsea,2,1,H,1,0,H,M Oliver,1.85,0.92,15,8,6,3,10,13,7,4,1,2,0,0,1.9,3.6,4.2\n"
    "E0,01/11/2026,15:00,Everton,Fulham,0,0,D,0,0,D,A Taylor,0.71,0.64,9,11,2,4,12,9,5,6,2,1,0,1,2.6,3.2,2.8\n"
    ",,,,,,,,,,,,,,,,,,,,,,,,,,,,\n"
)
OLD = (
    "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HTHG,HTAG,HTR,Referee,"
    "HS,AS,HST,AST,HF,AF,HC,AC,HY,AY,HR,AR,BbAvH\n"
    "E0,11/08/17,Arsenal,Leicester,4,3,H,2,2,D,M Dean,27,6,10,3,9,12,9,4,0,1,0,0,1.49\n"
)
```

`tests/sources/test_football_data_uk_parse.py`:
```python
from datetime import date

import pandas as pd
import pytest

from fpred.sources.base import CANONICAL_MATCH_COLUMNS
from fpred.sources.football_data_uk import (
    current_season_start, match_url, parse_matches_csv, season_code, season_label,
)
from tests.samples import NEW, OLD


def test_season_helpers() -> None:
    assert season_code(2025) == "2526"
    assert season_label(2025) == "2025-26"
    assert current_season_start(date(2026, 11, 7)) == 2026
    assert current_season_start(date(2027, 3, 1)) == 2026
    assert current_season_start(date(2026, 7, 1)) == 2026
    assert match_url("E0", 2026) == "https://www.football-data.co.uk/mmz4281/2627/E0.csv"


def test_new_format_maps_columns_and_drops_blank_rows() -> None:
    df = parse_matches_csv(b"\xef\xbb\xbf" + NEW.encode(), "E0", 2026)
    assert tuple(df.columns) == CANONICAL_MATCH_COLUMNS
    assert len(df) == 2
    first = df.iloc[0]
    assert (first.competition, first.season, first.match_date) == ("E0", "2026-27", "2026-08-16")
    assert (first.home_team, first.away_team, first.referee) == ("Arsenal", "Chelsea", "M Oliver")
    assert (first.home_goals, first.away_corners, first.away_yellows) == (2, 4, 2)
    assert first.home_xg == pytest.approx(1.85)
    assert str(df["home_goals"].dtype) == "Int64"


def test_uk_times_become_utc() -> None:
    df = parse_matches_csv(NEW.encode(), "E0", 2026)
    assert df.iloc[0].kickoff_utc == "2026-08-16T11:30:00Z"  # BST, UTC+1
    assert df.iloc[1].kickoff_utc == "2026-11-01T15:00:00Z"  # GMT, UTC+0


def test_old_format_two_digit_year_no_time_no_xg() -> None:
    df = parse_matches_csv(OLD.encode(), "E0", 2017)
    row = df.iloc[0]
    assert row.match_date == "2017-08-11"
    assert row.kickoff_utc is None
    assert row.season == "2017-18"
    assert pd.isna(row.home_xg)
    assert row.home_shots == 27


def test_windows_1252_names_decode() -> None:
    text = OLD.replace("Leicester", "Atlético")
    df = parse_matches_csv(text.encode("cp1252"), "E0", 2017)
    assert df.iloc[0].away_team == "Atlético"
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/sources/test_football_data_uk_parse.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.sources'`

- [ ] **Step 4: Implement `base.py`, then the helpers and `parse_matches_csv` in `football_data_uk.py`**

Decode with `utf-8-sig`, falling back to `cp1252` on `UnicodeDecodeError`. Read with `pandas.read_csv(io.StringIO(text), dtype=str)`, drop rows where `HomeTeam` is empty. Parse `Date` with `%d/%m/%Y`, falling back to `%d/%m/%y`. When `Time` exists, combine it with the date, `tz_localize("Europe/London")`, convert to UTC and format as `%Y-%m-%dT%H:%M:%SZ`. Cast `INT_COLUMNS` with `pd.to_numeric(...).astype("Int64")` and xG to float.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest -v`
Expected: all tests PASS (the 4 existing plus 5 new)

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock src/fpred/sources tests/__init__.py tests/samples.py tests/sources
git commit -m "feat: parse football-data.co.uk match files into a canonical table"
```

---

### Task 2: Downloading and the raw store

**Files:**
- Create: `src/fpred/sources/http.py`, `src/fpred/sources/raw_store.py`
- Modify: `src/fpred/sources/football_data_uk.py` (add the `FootballDataUK` class)
- Test: `tests/sources/test_raw_store.py`, `tests/sources/test_football_data_uk_fetch.py`

**Interfaces:**
- Consumes: `SourceError`, `SourceCapabilities`, `parse_matches_csv`, `match_url`, `current_season_start`, `season_code` (Task 1).
- Produces (`http.py`): `Fetcher = Callable[[str], bytes]`; `USER_AGENT = "fpred/0.1 (personal football predictor)"`; `http_get(url: str, timeout: float = 30.0) -> bytes`, which raises `SourceError` whose message contains the URL on any HTTP or network error.
- Produces (`raw_store.py`):
  - `@dataclass(frozen=True) class RawRecord: path: Path; url: str; sha256: str; downloaded_at_utc: str`
  - `class RawStore(raw_dir: Path)` with `path_for(source: str, name: str) -> Path` (`raw_dir/source/name`), `has(source, name) -> bool`, `read(source, name) -> bytes`, `save(source: str, name: str, content: bytes, url: str, now: datetime) -> RawRecord`. `save` writes to a temporary file in the same folder, then `os.replace`s it, and writes the sidecar `name + ".meta.json"` with keys `url`, `sha256`, `downloaded_at_utc`.
- Produces (`football_data_uk.py`): `class FootballDataUK(raw_store: RawStore, fetcher: Fetcher = http_get, today: Callable[[], date] = <UTC today>, now: Callable[[], datetime] = <UTC now>)`, which satisfies `DataSource`, with `capabilities.name == "football_data_uk"`, `competitions == ("E0",)` in this phase, and `needs_key == False`. `fetch_matches` uses raw file name `f"{competition}_{season_code}.csv"`. Past seasons already in the raw store are read from it; the current season is always downloaded again.

- [ ] **Step 1: Write the failing tests**

`tests/sources/test_raw_store.py`:
```python
import hashlib, json
from datetime import datetime, timezone

import pytest

from fpred.sources.raw_store import RawStore

NOW = datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc)


def test_save_is_byte_exact_with_sidecar(tmp_path) -> None:
    store = RawStore(tmp_path)
    content = b"\xef\xbb\xbfDiv,Date\r\nE0,01/11/2026\r\n"
    rec = store.save("football_data_uk", "E0_2627.csv", content, "https://x/E0.csv", NOW)
    assert store.read("football_data_uk", "E0_2627.csv") == content
    meta = json.loads((rec.path.parent / "E0_2627.csv.meta.json").read_text())
    assert meta == {"url": "https://x/E0.csv",
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "downloaded_at_utc": "2026-11-07T12:00:00Z"}


def test_failed_write_leaves_no_partial_file(tmp_path, monkeypatch) -> None:
    store = RawStore(tmp_path)
    monkeypatch.setattr("fpred.sources.raw_store.os.replace",
                        lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        store.save("football_data_uk", "E0_2627.csv", b"data", "u", NOW)
    assert not store.has("football_data_uk", "E0_2627.csv")
    assert list((tmp_path / "football_data_uk").glob("*")) == []
```

`tests/sources/test_football_data_uk_fetch.py`:
```python
from datetime import date, datetime, timezone

import pytest

from fpred.sources.base import DataSource, SourceError
from fpred.sources.football_data_uk import FootballDataUK
from fpred.sources.raw_store import RawStore
from tests.samples import NEW, OLD


class FakeFetcher:
    def __init__(self, payload: bytes) -> None:
        self.payload, self.calls = payload, []

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        return self.payload


def make(tmp_path, payload):
    fetch = FakeFetcher(payload)
    src = FootballDataUK(RawStore(tmp_path), fetcher=fetch,
                         today=lambda: date(2026, 11, 7),
                         now=lambda: datetime(2026, 11, 7, tzinfo=timezone.utc))
    return src, fetch


def test_is_a_data_source(tmp_path) -> None:
    src, _ = make(tmp_path, OLD.encode())
    assert isinstance(src, DataSource)
    assert src.capabilities.name == "football_data_uk"


def test_past_season_downloaded_once(tmp_path) -> None:
    src, fetch = make(tmp_path, OLD.encode())
    src.fetch_matches("E0", 2017)
    df = src.fetch_matches("E0", 2017)
    assert fetch.calls == ["https://www.football-data.co.uk/mmz4281/1718/E0.csv"]
    assert len(df) == 1


def test_current_season_always_refreshed(tmp_path) -> None:
    src, fetch = make(tmp_path, NEW.encode())
    src.fetch_matches("E0", 2026)
    src.fetch_matches("E0", 2026)
    assert len(fetch.calls) == 2


def test_fetch_error_propagates_as_source_error(tmp_path) -> None:
    def boom(url: str) -> bytes:
        raise SourceError(f"HTTP 429 for {url}")
    src = FootballDataUK(RawStore(tmp_path), fetcher=boom, today=lambda: date(2026, 11, 7))
    with pytest.raises(SourceError, match="1718/E0.csv"):
        src.fetch_matches("E0", 2017)
```


- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/sources -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.sources.raw_store'`

- [ ] **Step 3: Implement `http_get`, `RawStore` and `FootballDataUK`**

`http_get` uses `urllib.request.Request(url, headers={"User-Agent": USER_AGENT})` and `urlopen(..., timeout=timeout)`; it wraps `HTTPError`/`URLError`/`TimeoutError` in `SourceError(f"... {url}")`. `RawStore.save` uses `tempfile.NamedTemporaryFile(dir=..., delete=False)` and removes the temp file if `os.replace` fails.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add src/fpred/sources tests/sources
git commit -m "feat: download football-data.co.uk seasons into an untouched raw store"
```

---

### Task 3: Quality checks

**Files:**
- Create: `src/fpred/quality.py`
- Test: `tests/test_quality.py`

**Interfaces:**
- Consumes: `CANONICAL_MATCH_COLUMNS`, `INT_COLUMNS` (Task 1).
- Produces:
  - `@dataclass(frozen=True) class QualityIssue: level: Literal["error", "warning"]; kind: str; row: str; detail: str`, where `row` reads like `"E0 2026-27 2026-08-16 Arsenal v Chelsea"`
  - `@dataclass(frozen=True) class QualityResult: clean: pd.DataFrame; issues: list[QualityIssue]`
  - `check_matches(df: pd.DataFrame) -> QualityResult`

Rules (design call): errors remove the row; warnings keep it.

| kind | level | condition |
|---|---|---|
| `no_result` | error | `home_goals` or `away_goals` missing |
| `negative_value` | error | any `INT_COLUMNS` value < 0 |
| `sot_above_shots` | error | `home_sot > home_shots` or `away_sot > away_shots` |
| `ht_above_ft` | error | half-time goals > full-time goals for either side |
| `duplicate` | warning | same (competition, season, match_date, home_team, away_team) more than once; keep the last |
| `missing_stats` | warning | any of shots, shots on target, fouls, corners, yellows or reds missing |

- [ ] **Step 1: Write the failing tests**

```python
import pandas as pd

from fpred.quality import check_matches
from fpred.sources.football_data_uk import parse_matches_csv
from tests.samples import NEW


def base() -> pd.DataFrame:
    return parse_matches_csv(NEW.encode(), "E0", 2026)


def kinds(result) -> list[str]:
    return sorted(i.kind for i in result.issues)


def test_clean_data_passes_untouched() -> None:
    result = check_matches(base())
    assert result.issues == []
    assert len(result.clean) == 2


def test_impossible_rows_are_removed_with_errors() -> None:
    df = base()
    df.loc[0, "home_sot"] = 99          # more than 15 shots
    df.loc[1, "ht_home_goals"] = 3      # final score was 0-0
    result = check_matches(df)
    assert kinds(result) == ["ht_above_ft", "sot_above_shots"]
    assert all(i.level == "error" for i in result.issues)
    assert result.clean.empty
    assert result.issues[0].row.startswith("E0 2026-27 ")


def test_missing_result_and_negative_values_are_errors() -> None:
    df = base()
    df.loc[0, "home_goals"] = pd.NA
    df.loc[1, "away_fouls"] = -1
    result = check_matches(df)
    assert kinds(result) == ["negative_value", "no_result"]
    assert result.clean.empty


def test_duplicates_keep_last_and_missing_stats_warn() -> None:
    df = pd.concat([base(), base().iloc[[0]]], ignore_index=True)
    df.loc[2, "home_goals"] = 3
    df.loc[1, "home_corners"] = pd.NA
    result = check_matches(df)
    assert kinds(result) == ["duplicate", "missing_stats"]
    assert all(i.level == "warning" for i in result.issues)
    assert len(result.clean) == 2
    arsenal = result.clean[result.clean.home_team == "Arsenal"].iloc[0]
    assert arsenal.home_goals == 3
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_quality.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.quality'`

- [ ] **Step 3: Implement `check_matches` in `src/fpred/quality.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add src/fpred/quality.py tests/test_quality.py
git commit -m "feat: quality checks split match rows into clean rows and issues"
```

---

### Task 4: Database: schema, teams and idempotent match loading

**Files:**
- Create: `src/fpred/db/__init__.py`, `src/fpred/db/schema.py`, `src/fpred/db/connection.py`, `src/fpred/db/teams.py`, `src/fpred/db/matches.py`
- Test: `tests/db/__init__.py`, `tests/db/test_teams.py`, `tests/db/test_matches.py`

**Interfaces:**
- Consumes: `CANONICAL_MATCH_COLUMNS`, `parse_matches_csv` (Task 1).
- Produces:
  - `connect(db_path: Path) -> sqlite3.Connection`: creates the parent folder, turns on `PRAGMA foreign_keys = ON`, sets `row_factory = sqlite3.Row`
  - `init_db(conn: sqlite3.Connection) -> None`: runs `SCHEMA_SQL`; safe to run repeatedly
  - `resolve_team(conn, source: str, name: str, *, create: bool) -> int | None`: finds `team_aliases(source, alias)`. If it's missing and `create`, it adds `teams(name)` (reusing an existing team with that exact name) and the alias. If it's missing and not `create`, it records `unmatched_names(source, name, first_seen_utc)` and returns `None`.
  - `list_unmatched(conn) -> list[tuple[str, str]]`: `(source, name)` pairs
  - `@dataclass(frozen=True) class UpsertResult: inserted: int; updated: int`
  - `upsert_matches(conn, df: pd.DataFrame, source: str, now: datetime) -> UpsertResult`: teams resolved with `create=True` (football_data_uk is the primary source)
  - `season_counts(conn) -> pd.DataFrame` with columns `competition, season, matches, first_date, last_date`, sorted by competition then season

Schema (`SCHEMA_SQL`):
```sql
CREATE TABLE IF NOT EXISTS teams (
  team_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS team_aliases (
  source TEXT NOT NULL, alias TEXT NOT NULL,
  team_id INTEGER NOT NULL REFERENCES teams(team_id),
  PRIMARY KEY (source, alias));
CREATE TABLE IF NOT EXISTS unmatched_names (
  source TEXT NOT NULL, name TEXT NOT NULL, first_seen_utc TEXT NOT NULL,
  PRIMARY KEY (source, name));
CREATE TABLE IF NOT EXISTS matches (
  match_id INTEGER PRIMARY KEY,
  competition TEXT NOT NULL, season TEXT NOT NULL,
  match_date TEXT NOT NULL, kickoff_utc TEXT,
  home_team_id INTEGER NOT NULL REFERENCES teams(team_id),
  away_team_id INTEGER NOT NULL REFERENCES teams(team_id),
  home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL,
  ht_home_goals INTEGER, ht_away_goals INTEGER,
  home_shots INTEGER, away_shots INTEGER, home_sot INTEGER, away_sot INTEGER,
  home_fouls INTEGER, away_fouls INTEGER, home_corners INTEGER, away_corners INTEGER,
  home_yellows INTEGER, away_yellows INTEGER, home_reds INTEGER, away_reds INTEGER,
  referee TEXT, home_xg REAL, away_xg REAL,
  source TEXT NOT NULL, loaded_at_utc TEXT NOT NULL,
  UNIQUE (competition, season, match_date, home_team_id, away_team_id));
```

- [ ] **Step 1: Write the failing tests**

`tests/db/test_teams.py`:
```python
from fpred.db.connection import connect, init_db
from fpred.db.teams import list_unmatched, resolve_team


def test_primary_source_creates_and_reuses(tmp_path) -> None:
    conn = connect(tmp_path / "t.db"); init_db(conn); init_db(conn)
    a = resolve_team(conn, "football_data_uk", "Man United", create=True)
    assert a == resolve_team(conn, "football_data_uk", "Man United", create=True)
    assert a != resolve_team(conn, "football_data_uk", "Man City", create=True)


def test_unknown_name_from_secondary_source_is_listed_not_guessed(tmp_path) -> None:
    conn = connect(tmp_path / "t.db"); init_db(conn)
    resolve_team(conn, "football_data_uk", "Man United", create=True)
    assert resolve_team(conn, "thesportsdb", "Manchester United", create=False) is None
    assert list_unmatched(conn) == [("thesportsdb", "Manchester United")]
```

`tests/db/test_matches.py`:
```python
from datetime import datetime, timezone

from fpred.db.connection import connect, init_db
from fpred.db.matches import season_counts, upsert_matches
from fpred.sources.football_data_uk import parse_matches_csv
from tests.samples import NEW

NOW = datetime(2026, 11, 7, tzinfo=timezone.utc)


def setup(tmp_path):
    conn = connect(tmp_path / "m.db"); init_db(conn)
    return conn, parse_matches_csv(NEW.encode(), "E0", 2026)


def test_second_load_adds_nothing(tmp_path) -> None:
    conn, df = setup(tmp_path)
    assert upsert_matches(conn, df, "football_data_uk", NOW).inserted == 2
    again = upsert_matches(conn, df, "football_data_uk", NOW)
    assert (again.inserted, again.updated) == (0, 2)
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 2


def test_corrected_score_updates_in_place(tmp_path) -> None:
    conn, df = setup(tmp_path)
    upsert_matches(conn, df, "football_data_uk", NOW)
    df.loc[0, "home_goals"] = 3
    upsert_matches(conn, df, "football_data_uk", NOW)
    row = conn.execute("SELECT home_goals, kickoff_utc, away_xg FROM matches "
                       "WHERE match_date = '2026-08-16'").fetchone()
    assert tuple(row) == (3, "2026-08-16T11:30:00Z", 0.92)


def test_missing_stats_stored_as_null_and_counts(tmp_path) -> None:
    conn, df = setup(tmp_path)
    df.loc[1, "home_corners"] = None
    upsert_matches(conn, df, "football_data_uk", NOW)
    assert conn.execute("SELECT home_corners FROM matches WHERE match_date = '2026-11-01'"
                        ).fetchone()[0] is None
    counts = season_counts(conn)
    assert counts.to_dict("records") == [{"competition": "E0", "season": "2026-27", "matches": 2,
                                          "first_date": "2026-08-16", "last_date": "2026-11-01"}]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/db -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.db'`

- [ ] **Step 3: Implement the schema, `connect`/`init_db`, `resolve_team`/`list_unmatched`, then `upsert_matches`/`season_counts`**

`upsert_matches` uses `INSERT ... ON CONFLICT(competition, season, match_date, home_team_id, away_team_id) DO UPDATE SET` (every non-key column) inside one transaction. Convert pandas `NA`/`NaN` to `None` before binding. `inserted` = row count after − row count before; `updated` = rows written − `inserted`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add src/fpred/db tests/db
git commit -m "feat: SQLite storage with team aliases and idempotent match loading"
```

---

### Task 5: Pipeline and command line

**Files:**
- Create: `src/fpred/pipeline.py`, `src/fpred/logging_setup.py`, `src/fpred/cli.py`
- Modify: `pyproject.toml` (script entry, pytest marker), `README.md` (a "Load the data" section), `docs/architecture.md` (a first line pointing to the spec as superseding it)
- Test: `tests/test_pipeline.py`, `tests/test_cli.py`, `tests/test_live_football_data_uk.py`

**Interfaces:**
- Consumes: `DataSource`, `SourceError` (Task 1); `FootballDataUK`, `RawStore`, `Fetcher` (Task 2); `check_matches` (Task 3); `connect`, `init_db`, `upsert_matches`, `season_counts` (Task 4); `get_paths`, `Paths` (existing `config.py`).
- Produces:
  - `last_n_seasons(today: date, n: int) -> list[int]`: oldest first, ending with `current_season_start(today)`
  - `@dataclass(frozen=True) class SeasonSummary: season: str; parsed: int; inserted: int; updated: int; errors: int; warnings: int; failed: str | None`
  - `load_history(conn, source: DataSource, competition: str, season_starts: list[int], now: datetime) -> list[SeasonSummary]`: a `SourceError` in one season is caught, recorded in `failed`, and the loop continues
  - `setup_logging(level: str = "INFO") -> None`
  - `main(argv: list[str] | None = None, *, paths: Paths | None = None, fetcher: Fetcher | None = None, today: date | None = None) -> int`
    - `fpred load-history --competition E0 --seasons 10` prints one line per season, then a total. It returns `1` if any season failed, otherwise `0`.
    - `fpred status` prints one line per (competition, season): `E0  2026-27  2 matches  2026-08-16 to 2026-11-01`, then any unmatched names. It returns `0`.
- `pyproject.toml`: `[project.scripts] fpred = "fpred.cli:main"`; under `[tool.pytest.ini_options]` add `markers = ["network: hits the real internet"]` and `addopts = "-m 'not network'"`.

- [ ] **Step 1: Write the failing tests**

`tests/test_pipeline.py`:
```python
from datetime import date, datetime, timezone

import pandas as pd

from fpred.db.connection import connect, init_db
from fpred.pipeline import last_n_seasons, load_history
from fpred.sources.base import SourceCapabilities, SourceError
from fpred.sources.football_data_uk import parse_matches_csv
from tests.samples import NEW, OLD

NOW = datetime(2026, 11, 7, tzinfo=timezone.utc)


class FakeSource:
    capabilities = SourceCapabilities("fake", ("E0",), (), False)

    def fetch_matches(self, competition: str, season_start: int) -> pd.DataFrame:
        if season_start == 2025:
            raise SourceError("HTTP 503 for https://example/2526/E0.csv")
        text = OLD if season_start == 2017 else NEW
        return parse_matches_csv(text.encode(), competition, season_start)


def test_last_n_seasons() -> None:
    assert last_n_seasons(date(2026, 11, 7), 3) == [2024, 2025, 2026]


def test_one_failed_season_does_not_stop_the_rest(tmp_path) -> None:
    conn = connect(tmp_path / "p.db"); init_db(conn)
    out = load_history(conn, FakeSource(), "E0", [2017, 2025, 2026], NOW)
    assert [s.season for s in out] == ["2017-18", "2025-26", "2026-27"]
    assert out[1].failed is not None and "2526/E0.csv" in out[1].failed
    assert (out[0].inserted, out[2].inserted) == (1, 2)
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 3
```

`tests/test_cli.py`:
```python
from datetime import date

from fpred.cli import main
from fpred.config import get_paths
from tests.samples import NEW, OLD


def fake_fetch(url: str) -> bytes:
    return (OLD if "/1718/" in url else NEW).encode()


def test_load_history_then_status(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    code = main(["load-history", "--competition", "E0", "--seasons", "10"],
                paths=paths, fetcher=fake_fetch, today=date(2026, 11, 7))
    assert code == 0
    assert (paths.raw / "football_data_uk" / "E0_2627.csv").is_file()
    assert main(["status"], paths=paths) == 0
    out = capsys.readouterr().out
    assert "E0  2026-27  2 matches  2026-08-16 to 2026-11-01" in out
    assert "E0  2017-18  1 matches" in out


def test_a_failed_season_gives_exit_code_1(tmp_path, capsys) -> None:
    def flaky(url: str) -> bytes:
        if "/2526/" in url:
            raise SourceError(f"HTTP 503 for {url}")
        return fake_fetch(url)
    code = main(["load-history", "--competition", "E0", "--seasons", "2"],
                paths=get_paths(tmp_path), fetcher=flaky, today=date(2026, 11, 7))
    assert code == 1
    assert "2025-26" in capsys.readouterr().out
```

(Add `from fpred.sources.base import SourceError` to the imports.)

`tests/test_live_football_data_uk.py`:
```python
import pytest

from fpred.sources.football_data_uk import match_url, parse_matches_csv
from fpred.sources.http import http_get


@pytest.mark.network
def test_real_2025_26_premier_league_file_parses() -> None:
    df = parse_matches_csv(http_get(match_url("E0", 2025)), "E0", 2025)
    assert len(df) == 380
    assert df["home_corners"].notna().all()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_pipeline.py tests/test_cli.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.pipeline'`

- [ ] **Step 3: Implement `last_n_seasons`, `load_history`, `setup_logging` and `main`; add the script entry and the pytest marker settings**

`load_history` per season: `fetch_matches` → `check_matches` → log each issue (errors at WARNING, warnings at INFO) → `upsert_matches(clean)`. `main` builds `FootballDataUK(RawStore(paths.raw), fetcher=fetcher or http_get, today=lambda: today or <UTC today>)`, calls `paths.ensure()` and `init_db`, and uses `argparse` subcommands.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest -v`
Expected: all PASS; the network test is deselected

- [ ] **Step 5: Run the real network check**

Run: `uv run pytest -m network -v`
Expected: 1 PASS. If it fails, the site's format has changed. Stop and report; don't loosen the test.

- [ ] **Step 6: Load the real data and check it by eye**

Run: `uv run fpred load-history --competition E0 --seasons 10`, then `uv run fpred status`
Expected: seasons 2017-18 to 2026-27 and exit code 0. Each of the 9 complete seasons shows `380 matches`, minus any rows the load output listed as quality errors for that season. 2026-27 shows this season's matches so far. Report every quality issue to the owner; don't hide or "fix" them in code.

- [ ] **Step 7: Update `README.md` and `docs/architecture.md`, then commit**

The README gets a "Load the data" section with the two commands. `docs/architecture.md` gets a first line: `Superseded by docs/superpowers/specs/2026-11-07-football-predictor-design.md where they differ.`

```bash
git add src/fpred pyproject.toml uv.lock README.md docs/architecture.md tests
git commit -m "feat: fpred load-history and status commands for Premier League history"
```

---

## Later phases (one plan each, written when the previous phase is done)

2. Replay and scoring system, including bookmaker benchmarks (adds odds parsing: `Avg*`/`AvgC*` from 2019-20 onwards, `BbAv*` before).
3. Goals model (Dixon-Coles) and all goal markets.
4. Corners and fouls, then red cards and woodwork.
5. Fixtures, daily job, frozen predictions (adds `fetch_fixtures` to `DataSource`).
6. API and phone web app (fixtures, match cards, slip), with a PIN.
7. Report card, Forebet entry, "disagree" flags.
8. The other 21 tier-1 divisions.
9. Champions League and Europa League (TheSportsDB, football-data.org; adds the source config file and priorities).
10. Tier-2 countries.
