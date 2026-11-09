# Phase 2: Goals Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Dixon-Coles goals model for the Premier League that produces every goal market (1X2, double chance, over/under 1.5 and 2.5, both teams to score, each team over 0.5, handicap), checked by replaying past seasons week by week against bookmaker odds, with one command that writes the report.

**Architecture:** First, valid results with broken stats are kept (owner decision), and average bookmaker odds are loaded next to the matches. The model fits team attack and defence strengths with time decay on matches strictly before a cut-off date, and turns them into a score grid. Every goal market is a sum over that grid. A walk-forward replay refits once a week, predicts that week's matches, and scores them against results and against margin-free bookmaker probabilities.

**Tech Stack:** Python 3.12, uv, pandas, numpy, scipy (new), SQLite, pytest.

**Spec:** `docs/superpowers/specs/2026-11-07-football-predictor-design.md` (sections 7, 8.4, 9.1, 9.2 and build step 2)

## Global Constraints

- Point-in-time rule: a prediction may only use data available before kickoff. Training data for a cut-off date is strictly earlier than that date.
- Windows, Python 3.12, uv. Run everything through `uv run`. New dependency: `scipy` only.
- Timestamps stored in UTC.
- Free data only. Odds come from the stored football-data.co.uk files; nothing new is downloaded.
- Every module gets pytest tests. Tests never touch the network unless marked `network`.
- Library code logs through `logging`; only `cli.py` prints.
- Market probabilities in the app are never presented as certainties. This phase only computes and reports them.

## Review Focus

1. **Promoted teams with no Premier League history.** Expect a prediction built from a "weak team" prior and flagged `known=False`, not a crash or an average-team guess. Pinned by Task 3's unseen-team test and Task 5's promoted-team test.
2. **Look-ahead leakage.** A match on or after the cut-off date must never change a prediction. Pinned by Task 3's future-match test and Task 5's changed-future-score test.
3. **Matches without odds** (rejected matches, seasons with only `BbAv*` columns, no closing odds before 2019-20). Expect the benchmark to be scored only on matches that have odds, with the counts shown. Pinned by Task 6's partial-odds test.
4. **Extreme strengths** (a very strong attack against a very weak defence). Expect a grid with no NaN or negative cells that sums to 1. Pinned by Task 3's extreme-strength test.
5. **Loading twice.** Re-running `load-history` must not duplicate odds, and a bad price (blank, 0, or 1.0 or below) must be skipped. Pinned by Task 2's tests.

## File Structure

| File | Responsibility |
|---|---|
| `src/fpred/quality.py` | Modify: stat-only problems blank the stat pair (warning); result problems still drop the row |
| `src/fpred/sources/base.py` | Add `ODDS_COLUMNS` and the `OddsSource` protocol |
| `src/fpred/sources/football_data_uk.py` | Add `parse_odds_csv` and `FootballDataUK.fetch_odds` |
| `src/fpred/db/schema.py` | Add the `odds` table |
| `src/fpred/db/odds.py` | `upsert_odds`, `benchmark_odds` |
| `src/fpred/pipeline.py`, `src/fpred/cli.py` | Load odds with matches; `fpred replay` |
| `src/fpred/config.py` | Add the `reports` path |
| `src/fpred/models/goals.py` | `training_matches`, `fit_goals`, `GoalsParams`, `score_grid` |
| `src/fpred/markets/goals_markets.py` | `goal_markets` from a score grid |
| `src/fpred/evaluate/replay.py` | Weekly walk-forward replay |
| `src/fpred/evaluate/metrics.py` | Implied probabilities, log loss, Brier score, calibration table |
| `src/fpred/evaluate/report.py` | Summary vs bookmakers; Markdown report |
| `tests/synthetic.py` | A simulated league with known strengths, shared by the model tests |

---

### Task 1: Keep valid results whose stats are impossible

**Files:**
- Modify: `src/fpred/quality.py`
- Test: `tests/test_quality.py` (two existing tests change; one new test)

**Interfaces:**
- Produces: unchanged `check_matches(df) -> QualityResult`, with these rule changes **(owner, spec 8.4)**:
  - `sot_above_shots` is now a **warning**. That side's `*_shots` and `*_sot` are set to NA, and the row is kept.
  - `negative_value`:
    - in a goal column (`home_goals`, `away_goals`, `ht_home_goals`, `ht_away_goals`), it is still an **error** and the row is dropped;
    - in any other count column, it is a **warning** and only that cell is set to NA.
  - `no_team`, `no_result` and `ht_above_ft` are unchanged (errors).

- [ ] **Step 1: Update the two tests and add one**

In `tests/test_quality.py`, replace `test_impossible_rows_are_removed_with_errors` and `test_missing_result_and_negative_values_are_errors` with:

```python
def test_result_problems_still_remove_the_row() -> None:
    df = base()
    df.loc[1, "ht_home_goals"] = 3      # final score was 0-0
    df.loc[0, "home_goals"] = pd.NA
    result = check_matches(df)
    assert kinds(result) == ["ht_above_ft", "no_result"]
    assert all(i.level == "error" for i in result.issues)
    assert result.clean.empty


def test_impossible_stats_are_blanked_but_the_result_is_kept() -> None:
    df = base()
    df.loc[0, "away_sot"] = 9           # away side had 8 shots
    df.loc[1, "away_fouls"] = -1
    result = check_matches(df)
    assert kinds(result) == ["negative_value", "sot_above_shots"]
    assert all(i.level == "warning" for i in result.issues)
    assert len(result.clean) == 2
    arsenal = result.clean.iloc[0]
    assert pd.isna(arsenal.away_sot) and pd.isna(arsenal.away_shots)
    assert (arsenal.home_shots, arsenal.home_sot, arsenal.home_goals) == (15, 6, 2)
    assert pd.isna(result.clean.iloc[1].away_fouls)


def test_negative_goals_are_still_an_error() -> None:
    df = base()
    df.loc[1, "ht_away_goals"] = -1
    result = check_matches(df)
    assert kinds(result) == ["negative_value"]
    assert result.issues[0].level == "error"
    assert len(result.clean) == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_quality.py -v`
Expected: the two new stat tests FAIL (the rows are currently dropped as errors).

- [ ] **Step 3: Implement the rule changes in `check_matches`**

The `missing_stats` warning must not fire for cells this function blanked itself. The issue detail names the blanked columns.

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add src/fpred/quality.py tests/test_quality.py
git commit -m "feat: keep valid results whose stats are impossible; blank only the bad stats"
```

---

### Task 2: Bookmaker odds stored next to the matches

**Files:**
- Modify: `src/fpred/sources/base.py`, `src/fpred/sources/football_data_uk.py`, `src/fpred/db/schema.py`, `src/fpred/pipeline.py`, `src/fpred/cli.py`
- Create: `src/fpred/db/odds.py`
- Test: `tests/sources/test_football_data_uk_odds.py`, `tests/db/test_odds.py`, `tests/test_pipeline.py` (one new test)

**Interfaces:**
- Consumes: `FootballDataUK`, `RawStore`, `parse_matches_csv` internals (decode, required columns, date parsing) (Phase 1); `resolve_team` (Phase 1); `load_history`, `SeasonSummary` (Phase 1).
- Produces:
  - `ODDS_COLUMNS: tuple[str, ...] = ("competition", "season", "match_date", "home_team", "away_team", "bookmaker", "market", "selection", "is_closing", "price")` in `base.py`
  - `@runtime_checkable class OddsSource(Protocol)` with `fetch_odds(self, competition: str, season_start: int) -> pd.DataFrame` in `base.py`
  - `parse_odds_csv(content: bytes, competition: str, season_start: int) -> pd.DataFrame` with `ODDS_COLUMNS`. `bookmaker` is always `"market_avg"`; `market` is `"1X2"` (selections `"H"`, `"D"`, `"A"`) or `"OU2.5"` (selections `"over"`, `"under"`); `is_closing` is a bool. Column mapping:

    | Odds | 2019-20 onward | Up to 2018-19 |
    |---|---|---|
    | 1X2, pre-match | `AvgH`, `AvgD`, `AvgA` | `BbAvH`, `BbAvD`, `BbAvA` |
    | 1X2, closing | `AvgCH`, `AvgCD`, `AvgCA` | none |
    | O/U 2.5, pre-match | `Avg>2.5`, `Avg<2.5` | `BbAv>2.5`, `BbAv<2.5` |
    | O/U 2.5, closing | `AvgC>2.5`, `AvgC<2.5` | none |

    Prices that are missing, not numbers, or `<= 1.0` are left out.
  - `FootballDataUK.fetch_odds(competition, season_start) -> pd.DataFrame`: parses the stored raw file for that season (written by `fetch_matches`); raises `SourceError` if there is none
  - `odds` table in `SCHEMA_SQL`:
    ```sql
    CREATE TABLE IF NOT EXISTS odds (
      match_id INTEGER NOT NULL REFERENCES matches(match_id),
      bookmaker TEXT NOT NULL, market TEXT NOT NULL, selection TEXT NOT NULL,
      is_closing INTEGER NOT NULL, price REAL NOT NULL,
      PRIMARY KEY (match_id, bookmaker, market, selection, is_closing));
    ```
  - `upsert_odds(conn, odds: pd.DataFrame, source: str) -> int` in `db/odds.py`: rows written. Matches are found through `team_aliases` for `source` plus (competition, season, match_date); rows with no stored match are skipped and not counted.
  - `benchmark_odds(conn, competition: str, seasons: list[str]) -> pd.DataFrame` with columns `match_id, market, selection, price`: per match and market, closing prices if all selections of that market have one, otherwise pre-match prices
  - `SeasonSummary` gains `odds: int = 0`. `load_history` loads odds after matches when `isinstance(source, OddsSource)`, inside the same per-season `try`. The CLI season line adds `  {s.odds} odds`.

- [ ] **Step 1: Write the failing tests**

`tests/sources/test_football_data_uk_odds.py`:
```python
from fpred.sources.base import ODDS_COLUMNS
from fpred.sources.football_data_uk import parse_odds_csv

NEW_ODDS = (
    "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,AvgH,AvgD,AvgA,Avg>2.5,Avg<2.5,"
    "AvgCH,AvgCD,AvgCA,AvgC>2.5,AvgC<2.5\n"
    "E0,16/08/2026,12:30,Arsenal,Chelsea,2,1,1.90,3.60,4.20,1.80,2.05,1.85,3.70,4.40,1.75,2.10\n"
    "E0,01/11/2026,15:00,Everton,Fulham,0,0,2.60,,2.80,abc,1.0,2.55,3.20,2.85,,\n"
)
OLD_ODDS = (
    "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,BbAvH,BbAvD,BbAvA,BbAv>2.5,BbAv<2.5\n"
    "E0,11/08/17,Arsenal,Leicester,4,3,1.49,4.35,7.10,1.62,2.33\n"
)


def test_new_format_pre_match_and_closing() -> None:
    df = parse_odds_csv(NEW_ODDS.encode(), "E0", 2026)
    assert tuple(df.columns) == ODDS_COLUMNS
    arsenal = df[df.home_team == "Arsenal"]
    assert len(arsenal) == 10  # 3 + 2 pre-match, 3 + 2 closing
    closing_home = arsenal[(arsenal.market == "1X2") & (arsenal.selection == "H") & arsenal.is_closing]
    assert closing_home.price.tolist() == [1.85]
    assert set(df.bookmaker) == {"market_avg"}


def test_bad_prices_are_left_out() -> None:
    df = parse_odds_csv(NEW_ODDS.encode(), "E0", 2026)
    everton = df[df.home_team == "Everton"]
    # pre-match: D blank, over "abc", under 1.0 -> only H and A kept; closing: 1X2 only
    assert sorted(zip(everton.market, everton.selection, everton.is_closing)) == [
        ("1X2", "A", False), ("1X2", "A", True), ("1X2", "D", True),
        ("1X2", "H", False), ("1X2", "H", True)]


def test_old_format_uses_betbrain_averages() -> None:
    df = parse_odds_csv(OLD_ODDS.encode(), "E0", 2017)
    assert len(df) == 5 and not df.is_closing.any()
    assert df[df.selection == "over"].price.tolist() == [1.62]
```

`tests/db/test_odds.py`:
```python
from datetime import datetime, timezone

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.db.odds import benchmark_odds, upsert_odds
from fpred.sources.football_data_uk import parse_matches_csv, parse_odds_csv
from tests.samples import NEW
from tests.sources.test_football_data_uk_odds import NEW_ODDS

NOW = datetime(2026, 11, 8, tzinfo=timezone.utc)


def loaded(tmp_path):
    conn = connect(tmp_path / "o.db"); init_db(conn)
    upsert_matches(conn, parse_matches_csv(NEW.encode(), "E0", 2026), "football_data_uk", NOW)
    return conn, parse_odds_csv(NEW_ODDS.encode(), "E0", 2026)


def test_loading_twice_does_not_duplicate(tmp_path) -> None:
    conn, odds = loaded(tmp_path)
    assert upsert_odds(conn, odds, "football_data_uk") == 15
    assert upsert_odds(conn, odds, "football_data_uk") == 15
    assert conn.execute("SELECT COUNT(*) FROM odds").fetchone()[0] == 15


def test_odds_for_unknown_matches_are_skipped(tmp_path) -> None:
    conn, odds = loaded(tmp_path)
    odds.loc[odds.home_team == "Everton", "match_date"] = "2026-11-02"
    assert upsert_odds(conn, odds, "football_data_uk") == 10


def test_benchmark_prefers_complete_closing_prices(tmp_path) -> None:
    conn, odds = loaded(tmp_path)
    upsert_odds(conn, odds, "football_data_uk")
    b = benchmark_odds(conn, "E0", ["2026-27"])
    arsenal_ou = b[(b.market == "OU2.5") & (b.price.isin([1.75, 2.10, 1.80, 2.05]))]
    assert sorted(arsenal_ou.price) == [1.75, 2.10]          # closing used
    everton_1x2 = b[(b.market == "1X2") & (b.price.isin([2.55, 3.20, 2.85, 2.60, 2.80]))]
    assert sorted(everton_1x2.price) == [2.55, 2.85, 3.20]    # closing is complete for 1X2
    assert b[b.market == "OU2.5"].shape[0] == 2               # Everton has no usable O/U pair
```

In `tests/test_pipeline.py`, add a test that a source satisfying `OddsSource` gets its odds loaded. `SeasonSummary.odds` equals the number written by `upsert_odds` (use `NEW` plus `NEW_ODDS`, expect `odds == 15`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/sources/test_football_data_uk_odds.py tests/db/test_odds.py tests/test_pipeline.py -q`
Expected: FAIL with `ImportError` (`parse_odds_csv`, `fpred.db.odds`)

- [ ] **Step 3: Implement**

Do these in order: `ODDS_COLUMNS` and `OddsSource`, then `parse_odds_csv` (reuse Phase 1's decoding, required-column check and date parsing), then `fetch_odds`, the schema, `upsert_odds`, `benchmark_odds`, and finally the pipeline and CLI wiring.

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add src/fpred tests
git commit -m "feat: store average bookmaker odds (1X2, O/U 2.5) next to matches"
```

---

### Task 3: Dixon-Coles goals model

**Files:**
- Modify: `pyproject.toml` (`uv add scipy`)
- Create: `src/fpred/models/__init__.py`, `src/fpred/models/goals.py`, `tests/synthetic.py`
- Test: `tests/models/__init__.py`, `tests/models/test_goals.py`

**Interfaces:**
- Consumes: the `matches` and `teams` tables (Phase 1).
- Produces:
  - `training_matches(conn, competition: str, as_of: date, window_days: int = 1095) -> pd.DataFrame`: columns `match_date, home_team, away_team, home_goals, away_goals` (team names from `teams.name`), with `as_of - window_days <= match_date < as_of`
  - `@dataclass(frozen=True) class GoalsParams: attack: dict[str, float]; defence: dict[str, float]; home: float; rho: float; as_of: date`, with method `rating(team: str) -> tuple[float, float, bool]` returning `(attack, defence, known)`. For a team not in the fit, it returns the mean attack and mean defence of the 3 fitted teams with the lowest `attack - defence`, with `known=False`.
  - `fit_goals(matches: pd.DataFrame, as_of: date, xi: float = 0.0019) -> GoalsParams`: drops rows with `match_date >= as_of` before fitting **(design call: xi 0.0019 per day, about a one-year half-life)**
  - `score_grid(params: GoalsParams, home_team: str, away_team: str, max_goals: int = 10) -> np.ndarray`: shape `(max_goals + 1, max_goals + 1)`, rows = home goals, columns = away goals, normalized to sum to 1
- Model (the algorithm the tests don't fully pin down):
  - home expected goals `lam = exp(attack[h] + defence[a] + home)`; away `mu = exp(attack[a] + defence[h])`, where a higher `defence` means more goals conceded
  - Dixon-Coles low-score factor `tau`: `(0,0): 1 - lam*mu*rho`, `(0,1): 1 + lam*rho`, `(1,0): 1 + mu*rho`, `(1,1): 1 - rho`, otherwise 1
  - minimize `-sum(w * (log tau + log Poisson(x; lam) + log Poisson(y; mu))) + 0.001 * (sum attack^2 + sum defence^2)`, with `w = exp(-xi * days_before_as_of)`
  - the mean attack is held at 0 (identifiability); `rho` is bounded to `[-0.2, 0.2]`; use `scipy.optimize.minimize(method="L-BFGS-B")`
  - in `score_grid`, the last row and the last column mean "`max_goals` or more": use the Poisson survival function there, so even an extreme mismatch keeps its probability mass. Clip `tau` at a small positive floor, then normalize, so no cell is negative or NaN.
  - pass the analytic gradient to `minimize` (`jac=True`); the replay refits about 40 times per season
- `tests/synthetic.py`: `simulate_league(seasons: int, start_year: int = 2020, teams: int = 20, home: float = 0.25, seed: int = 7) -> pd.DataFrame` returns the canonical match columns (stats NA, `competition="E0"`, `season` labels like `"2020-21"`). Each season is a double round robin (circle method) on 38 Saturdays, 7 days apart, starting on the first Saturday on or after 10 August of that year. True attack is `numpy.linspace(-0.4, 0.4, teams)` and true defence is `numpy.linspace(0.3, -0.3, teams)` for teams named `"T00"`..`"T19"`. Goals are Poisson with the model above and `rho = 0`. It also returns the true attack and defence as dicts: `-> tuple[pd.DataFrame, dict[str, float], dict[str, float]]`.

- [ ] **Step 1: Write the failing tests**

```python
from datetime import date

import numpy as np
import pandas as pd

from fpred.models.goals import GoalsParams, fit_goals, score_grid
from tests.synthetic import simulate_league


def as_training(df: pd.DataFrame) -> pd.DataFrame:
    return df[["match_date", "home_team", "away_team", "home_goals", "away_goals"]]


def test_fit_recovers_known_strengths() -> None:
    df, true_attack, _ = simulate_league(seasons=3)
    p = fit_goals(as_training(df), as_of=date(2023, 7, 1), xi=0.0)
    assert abs(p.home - 0.25) < 0.08
    teams = sorted(true_attack)
    assert np.corrcoef([p.attack[t] for t in teams], [true_attack[t] for t in teams])[0, 1] > 0.9


def test_matches_on_or_after_as_of_are_ignored() -> None:
    df = as_training(simulate_league(seasons=2)[0])
    future = pd.DataFrame([{"match_date": "2022-07-01", "home_team": "T00", "away_team": "T19",
                            "home_goals": 9, "away_goals": 0}])
    a = fit_goals(df, as_of=date(2022, 7, 1))
    b = fit_goals(pd.concat([df, future], ignore_index=True), as_of=date(2022, 7, 1))
    assert a == b


def test_recent_matches_count_more() -> None:
    df = as_training(simulate_league(seasons=3)[0])
    old = df["match_date"] < "2021-07-01"
    df.loc[old & (df.home_team == "T00"), "home_goals"] += 4     # T00 scored freely 3 years ago
    with_decay = fit_goals(df, as_of=date(2023, 7, 1), xi=0.0019).attack["T00"]
    without = fit_goals(df, as_of=date(2023, 7, 1), xi=0.0).attack["T00"]
    assert with_decay < without


def test_grid_is_a_distribution_and_rho_lifts_low_draws() -> None:
    base = GoalsParams({"A": 0.1, "B": -0.1}, {"A": -0.1, "B": 0.1}, 0.25, 0.0, date(2026, 1, 1))
    tilted = GoalsParams(base.attack, base.defence, 0.25, -0.1, base.as_of)
    g0, g1 = score_grid(base, "A", "B"), score_grid(tilted, "A", "B")
    assert g0.shape == (11, 11) and abs(g0.sum() - 1) < 1e-9 and abs(g1.sum() - 1) < 1e-9
    assert g1[0, 0] > g0[0, 0] and g1[1, 1] > g0[1, 1] and g1[1, 0] < g0[1, 0]


def test_extreme_strengths_still_give_a_valid_grid() -> None:
    p = GoalsParams({"A": 2.5, "B": -2.5}, {"A": -2.5, "B": 2.5}, 0.3, 0.2, date(2026, 1, 1))
    g = score_grid(p, "A", "B")
    assert np.isfinite(g).all() and (g >= 0).all() and abs(g.sum() - 1) < 1e-9


def test_unseen_team_gets_the_weak_team_prior() -> None:
    attack = {"A": 0.3, "B": 0.1, "C": -0.1, "D": -0.2, "E": -0.3}
    defence = {"A": -0.3, "B": -0.1, "C": 0.1, "D": 0.2, "E": 0.3}
    p = GoalsParams(attack, defence, 0.25, 0.0, date(2026, 1, 1))
    att, dfc, known = p.rating("Newcomers")
    assert known is False
    assert abs(att - (-0.2)) < 1e-12 and abs(dfc - 0.2) < 1e-12   # mean of C, D, E
    assert p.rating("A") == (0.3, -0.3, True)
```

Plus a test for `training_matches`: load `simulate_league(seasons=2)` with `upsert_matches` into a temporary database, then check that `training_matches(conn, "E0", date(2021, 9, 1))` returns only rows with `match_date < "2021-09-01"` and the expected column names.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/models -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.models'` (run `uv add scipy` first)

- [ ] **Step 3: Implement `simulate_league`, then `GoalsParams`, `fit_goals`, `score_grid` and `training_matches`**

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock src/fpred/models tests/synthetic.py tests/models
git commit -m "feat: Dixon-Coles goals model with time decay and a weak-team prior"
```

---

### Task 4: Goal markets from the score grid, plus half markets (owner, 2026-11-08)

**Files:**
- Create: `src/fpred/markets/__init__.py`, `src/fpred/markets/goals_markets.py`
- Modify: `src/fpred/models/goals.py` (add `first_half_share`)
- Test: `tests/markets/__init__.py`, `tests/markets/test_goals_markets.py`, `tests/models/test_goals.py` (one new test)

**Interfaces:**
- Consumes: a grid from `score_grid`; `GoalsParams.rating` (Task 3).
- Produces (half markets, owner request "over 3.5 in a half, first or second"):
  - `DEFAULT_FIRST_HALF_SHARE = 0.45` and `first_half_share(conn, competition: str, as_of: date, window_days: int = 1095) -> float` in `models/goals.py`: the sum of half-time goals divided by the sum of full-time goals, over matches with half-time scores in the same window as `training_matches`. It returns the default when there are no goals.
  - `HALF_LINES = (0.5, 1.5, 2.5, 3.5)` and `half_markets(params: GoalsParams, home_team: str, away_team: str, first_half_share: float) -> dict[str, float]`:
    - each side's first-half goals are Poisson(`expected * share`) and second-half goals Poisson(`expected * (1 - share)`), with `expected` = `lam` or `mu` as in `score_grid`; the halves are independent and there is no `rho`
    - keys: `ht_home, ht_draw, ht_away`; `h1_over_{l}, h1_under_{l}, h2_over_{l}, h2_under_{l}` for every line `l`; `either_half_over_3.5` = 1 − P(first half ≤ 3) × P(second half ≤ 3); `h1_more_goals, h2_more_goals, halves_equal`
- Produces (full match):
  - `HANDICAP_LINES: tuple[float, ...] = (-2.5, -1.5, -0.5, 0.5, 1.5, 2.5)` (half lines only, so there is never a push) **(design call)**
  - `goal_markets(grid: np.ndarray) -> dict[str, float]` with keys:
    - `home, draw, away, 1X, X2, 12`
    - `over_1.5, under_1.5, over_2.5, under_2.5`
    - `btts_yes, btts_no`
    - `home_over_0.5, away_over_0.5`
    - `home_ah_{line:+.1f}` = P(home goals + line > away goals), and `away_ah_{line:+.1f}` = P(away goals + line > home goals), for every line

- [ ] **Step 1: Write the failing test**

```python
import numpy as np
import pytest

from fpred.markets.goals_markets import goal_markets


def test_markets_from_a_known_grid() -> None:
    grid = np.zeros((4, 4))
    grid[0, 0], grid[1, 0], grid[1, 1], grid[3, 0] = 0.2, 0.3, 0.3, 0.2
    m = goal_markets(grid)
    expected = {
        "home": 0.5, "draw": 0.5, "away": 0.0, "1X": 1.0, "X2": 0.5, "12": 0.5,
        "over_1.5": 0.5, "under_1.5": 0.5, "over_2.5": 0.2, "under_2.5": 0.8,
        "btts_yes": 0.3, "btts_no": 0.7, "home_over_0.5": 0.8, "away_over_0.5": 0.3,
        "home_ah_-0.5": 0.5, "home_ah_-1.5": 0.2, "home_ah_-2.5": 0.2, "home_ah_+0.5": 1.0,
        "away_ah_+0.5": 0.5, "away_ah_+1.5": 0.8, "away_ah_+2.5": 0.8, "away_ah_+3.5": None,
    }
    for key, value in expected.items():
        if value is None:
            assert key not in m
        else:
            assert m[key] == pytest.approx(value), key


def test_half_markets_split_goals_by_the_first_half_share() -> None:
    from datetime import date
    from scipy.stats import poisson
    from fpred.markets.goals_markets import half_markets
    from fpred.models.goals import GoalsParams
    p = GoalsParams({"A": 0.0, "B": 0.0}, {"A": 0.0, "B": 0.0}, float(np.log(1.5)), 0.0,
                    date(2026, 1, 1))                       # lam 1.5, mu 1.0 -> 2.5 goals a match
    m = half_markets(p, "A", "B", first_half_share=0.45)
    first, second = 2.5 * 0.45, 2.5 * 0.55
    assert m["h1_over_3.5"] == pytest.approx(1 - poisson.cdf(3, first))
    assert m["h2_over_0.5"] == pytest.approx(1 - poisson.pmf(0, second))
    assert m["either_half_over_3.5"] == pytest.approx(
        1 - poisson.cdf(3, first) * poisson.cdf(3, second))
    assert m["h1_over_1.5"] + m["h1_under_1.5"] == pytest.approx(1)
    assert m["ht_home"] + m["ht_draw"] + m["ht_away"] == pytest.approx(1)
    assert m["h1_more_goals"] + m["h2_more_goals"] + m["halves_equal"] == pytest.approx(1)
    assert m["h2_more_goals"] > m["h1_more_goals"]          # 55% of goals come after half-time
```

In `tests/models/test_goals.py`, add: load `tests.samples.NEW` into a temporary database (Arsenal 2-1 with half-time 1-0, Everton 0-0) and assert `first_half_share(conn, "E0", date(2026, 12, 1)) == pytest.approx(1 / 3)`. Also assert that the share is `0.45` for a cut-off before any match (`date(2026, 1, 1)`).

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/markets tests/models -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.markets'`

- [ ] **Step 3: Implement `goal_markets`, `half_markets` and `first_half_share`**

Use numpy masks over the grid's index arrays.

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add src/fpred/markets src/fpred/models tests/markets tests/models
git commit -m "feat: every goal market from one score grid"
```

---

### Task 5: Weekly walk-forward replay

**Files:**
- Create: `src/fpred/evaluate/__init__.py`, `src/fpred/evaluate/replay.py`
- Test: `tests/evaluate/__init__.py`, `tests/evaluate/test_replay.py`

**Interfaces:**
- Consumes: `training_matches`, `fit_goals`, `score_grid` (Task 3); `goal_markets` (Task 4).
- Produces: `replay(conn, competition: str, seasons: list[str], xi: float = 0.0019, window_days: int = 1095) -> pd.DataFrame`.
  - One row per stored match in `seasons`, sorted by date.
  - Columns: `match_id, season, match_date, home_team, away_team, home_goals, away_goals, ht_home_goals, ht_away_goals, fitted_as_of, home_known, away_known`, plus one column per `goal_markets` key and per `half_markets` key (Task 4). `first_half_share` is recomputed at each weekly fit with the same cut-off.
  - `fitted_as_of` is the Monday on or before `match_date`. The model is refit once per distinct Monday on data strictly before it **(design call: weekly refits keep the replay fast; a midweek match uses data up to the previous Sunday)**.
  - Each fit logs at INFO.

- [ ] **Step 1: Write the failing tests**

```python
from datetime import date, datetime, timezone

import pandas as pd

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.evaluate.replay import replay
from tests.synthetic import simulate_league

NOW = datetime(2026, 11, 8, tzinfo=timezone.utc)


def league_db(tmp_path, df):
    conn = connect(tmp_path / "r.db"); init_db(conn)
    upsert_matches(conn, df, "football_data_uk", NOW)
    return conn


def test_every_match_predicted_from_the_past_only(tmp_path) -> None:
    conn = league_db(tmp_path, simulate_league(seasons=3)[0])
    out = replay(conn, "E0", ["2022-23"])
    assert len(out) == 380
    fitted = pd.to_datetime(out.fitted_as_of)
    assert (fitted.dt.weekday == 0).all()
    assert (fitted <= pd.to_datetime(out.match_date)).all()
    assert ((out.home + out.draw + out.away - 1).abs() < 1e-9).all()


def test_changing_a_later_score_does_not_change_earlier_predictions(tmp_path) -> None:
    df = simulate_league(seasons=3)[0]
    before = replay(league_db(tmp_path / "a", df), "E0", ["2022-23"])
    last = df.index[-1]
    df.loc[last, ["home_goals", "away_goals"]] = [9, 0]
    after = replay(league_db(tmp_path / "b", df), "E0", ["2022-23"])
    earlier = before.match_date < df.loc[last, "match_date"]
    assert before[earlier].home.equals(after[earlier].home)


def test_promoted_team_is_predicted_and_flagged(tmp_path) -> None:
    df = simulate_league(seasons=3)[0]
    newest = df.season == "2022-23"
    df.loc[newest, ["home_team", "away_team"]] = (
        df.loc[newest, ["home_team", "away_team"]].replace("T00", "Promoted FC"))
    out = replay(league_db(tmp_path, df), "E0", ["2022-23"])
    first = out[out.home_team == "Promoted FC"].iloc[0]
    assert first.home_known == False  # noqa: E712 (numpy bool)
    assert 0 < first.home < 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/evaluate/test_replay.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.evaluate'`

- [ ] **Step 3: Implement `replay`**

Warm-start each fit from the previous week's parameters if that helps speed. The tests don't require it.

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add src/fpred/evaluate tests/evaluate
git commit -m "feat: weekly walk-forward replay of the goals model"
```

---

### Task 6: Scoring against bookmakers, the report and `fpred replay`

**Files:**
- Create: `src/fpred/evaluate/metrics.py`, `src/fpred/evaluate/report.py`
- Modify: `src/fpred/config.py` (add `reports`), `src/fpred/cli.py`, `.gitignore` (`reports/`), `README.md`
- Test: `tests/evaluate/test_metrics.py`, `tests/evaluate/test_report.py`, `tests/test_cli.py` (one new test), `tests/test_config.py` (one new assertion)

**Interfaces:**
- Consumes: `replay` (Task 5); `benchmark_odds` (Task 2); `get_paths` (Phase 1).
- Produces:
  - `Paths.reports -> Path` = `root / "reports"`; `ensure()` also creates it
  - `implied_probabilities(prices: Sequence[float]) -> list[float]`: `1/price`, normalized to sum to 1 (removes the bookmaker margin)
  - `log_loss(probs: np.ndarray, outcomes: np.ndarray) -> float`: `probs` shape `(n, k)`, `outcomes` the class indices; mean of `-ln p[outcome]`, with `p` clipped to `[1e-12, 1]`
  - `brier(probs: np.ndarray, outcomes: np.ndarray) -> float`: mean over rows of `sum_k (p_k - onehot_k)^2`
  - `calibration_table(p: np.ndarray, hit: np.ndarray, bins: int = 10) -> pd.DataFrame`: columns `bucket, matches, predicted, observed`, equal-width buckets on `[0, 1]`, empty buckets left out
  - `@dataclass(frozen=True) class ReplayReport: summary: pd.DataFrame; calibration: dict[str, pd.DataFrame]`
  - `build_report(predictions: pd.DataFrame, odds: pd.DataFrame) -> ReplayReport`
    - summary columns: `market, matches, model_log_loss, model_brier, book_matches, book_log_loss_model, book_log_loss, book_brier_model, book_brier`
    - markets: `1X2` (3 classes: home, draw, away) and `HT 1X2` (3 classes, from the half-time score), plus binary `over_1.5`, `over_2.5`, `btts_yes`, `home_over_0.5`, `away_over_0.5`, `h1_over_1.5`, `either_half_over_2.5` (the owner's "3 goals in any half", Yes/No), `home_any_half_over_2.5`, `away_any_half_over_2.5` (one team scores 3+ in a half). Half markets are scored only on rows with a half-time score.
    - the `book_*` columns are filled only for `1X2` and `over_2.5`, scored on the matches that have odds (`book_matches`); `book_*_model` is the model scored on exactly those matches
    - calibration: `home`, `ht_home` and each binary market
  - `write_report(report: ReplayReport, path: Path) -> None`: Markdown. It contains the title `# Replay report`, the summary table, then one calibration table per market. A first paragraph says lower log loss and Brier score are better, and that the bookmaker columns use average odds with the margin removed.
  - CLI: `fpred replay --competition E0 --seasons 4` replays the last 4 seasons (`last_n_seasons`, labels via `season_label`). It writes `reports/replay_E0.md`, prints the summary table and the report path, and returns 0.

- [ ] **Step 1: Write the failing tests**

`tests/evaluate/test_metrics.py`:
```python
import numpy as np
import pytest

from fpred.evaluate.metrics import brier, calibration_table, implied_probabilities, log_loss


def test_implied_probabilities_remove_the_margin() -> None:
    p = implied_probabilities([2.0, 3.5, 4.0])
    raw = [0.5, 1 / 3.5, 0.25]
    assert p == pytest.approx([r / sum(raw) for r in raw]) and sum(p) == pytest.approx(1)


def test_log_loss_and_brier() -> None:
    probs = np.array([[0.5, 0.3, 0.2], [0.2, 0.2, 0.6]])
    outcomes = np.array([0, 2])
    assert log_loss(probs, outcomes) == pytest.approx(-(np.log(0.5) + np.log(0.6)) / 2)
    assert brier(probs, outcomes) == pytest.approx(((0.25 + 0.09 + 0.04) + (0.04 + 0.04 + 0.16)) / 2)
    assert log_loss(np.array([[1.0, 0.0]]), np.array([1])) == pytest.approx(-np.log(1e-12))


def test_calibration_table_buckets() -> None:
    t = calibration_table(np.array([0.05, 0.08, 0.62, 0.68]), np.array([0, 1, 1, 1]))
    assert t.matches.tolist() == [2, 2]
    assert t.observed.tolist() == pytest.approx([0.5, 1.0])
    assert t.predicted.tolist() == pytest.approx([0.065, 0.65])
```

`tests/evaluate/test_report.py`: build a 4-row `predictions` frame by hand (the replay columns needed: `match_id, home_goals, away_goals, home, draw, away, over_1.5, over_2.5, btts_yes, home_over_0.5, away_over_0.5`). Give it 1X2 odds for 2 of the matches only. Assert that:
- `summary` has `matches == 4` and `book_matches == 2` for `1X2`;
- `book_matches == 0` and NaN `book_log_loss` for `over_2.5`;
- `write_report` writes a file containing `# Replay report` and `| 1X2 |`.

`tests/test_cli.py`, new test: load `simulate_league(seasons=4, start_year=2023)` into the database at `get_paths(tmp_path).db`, then run `main(["replay", "--competition", "E0", "--seasons", "1"], paths=..., today=date(2026, 11, 8))`. Assert the exit code is 0 and `(tmp_path / "reports" / "replay_E0.md").is_file()`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/evaluate tests/test_cli.py tests/test_config.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.evaluate.metrics'`

- [ ] **Step 3: Implement the metrics, the report, `Paths.reports` and the CLI command**

Then add `reports/` to `.gitignore` and a "Check the model" section to `README.md`.

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS

- [ ] **Step 5: Load the odds and run the real replay**

Run: `uv run fpred load-history --seasons 10`, then `uv run fpred replay --seasons 4`
Expected:
- the load lines show odds counts;
- the 2021-22 season now shows 380 matches, because Newcastle v West Ham is back with its shot numbers blanked;
- the replay prints a summary with all six markets and writes `reports/replay_E0.md`.

Bookmakers usually score slightly better (lower log loss) than a pure goals model. Report the real numbers to the owner either way. Don't tune parameters to make the table look better in this phase.

- [ ] **Step 6: Commit**

```bash
git add src/fpred tests .gitignore README.md
git commit -m "feat: fpred replay scores the goals model against bookmaker odds"
```
