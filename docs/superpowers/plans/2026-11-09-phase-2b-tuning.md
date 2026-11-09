# Step 2b: Tuning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command, `fpred tune`, that chooses the goals model's prior strength and a calibration for each over-confident market using older seasons only. It then confirms the result on recent seasons and saves the settings plus an honest label for every market ("tested: beats guessing" or "not reliable yet") for the Chrome page.

**Architecture:** The prior strength becomes a parameter. For each candidate strength, replay the tuning seasons and keep the strength with the lowest 1X2 log loss. Replay the tuning seasons again with that strength, and fit a two-number logistic ("Platt") calibration per binary market on those predictions. Then replay the test seasons, apply the calibrations, score with the existing report, and save strength, calibrations and verdicts to `data/goals_settings.json`. Nothing about the test seasons feeds back into any setting.

**Tech Stack:** Python 3.12, uv, pandas, numpy, scipy, SQLite, pytest.

**Spec:** `docs/superpowers/specs/2026-11-07-football-predictor-design.md` (build step 2b, sections 9.2 and 5)

## Global Constraints

- Settings are chosen on older seasons only (up to 2022-23) and confirmed on 2023-24 onward. Test-season results never influence a setting.
- Point-in-time rule: a prediction may only use data available before kickoff.
- Market labels are exactly `"tested: beats guessing"` or `"not reliable yet"` (spec 2b). A market is "tested" only if its model log loss on the test seasons is below always-guess-the-average.
- Never present a probability as a certainty (spec 5). Calibrated probabilities stay strictly between 0 and 1.
- Windows, Python 3.12, uv. Every module tested; library code logs, only `cli.py` prints.

## Review Focus

1. **Test seasons leaking into a setting.** Changing a test-season result must not change the chosen strength or any calibration. Pinned by Task 3's no-peeking test.
2. **Probabilities of exactly 0 or 1 reaching the calibration.** Expect finite output strictly inside (0, 1). Pinned by Task 2's clip test.
3. **Contradictory markets after calibration.** Over + under must still equal 1, and over 1.5 must never be less likely than over 2.5. Pinned by Task 2's consistency test.
4. **A market with too few tuning examples.** Expect no calibration (identity) rather than a wild fit. Pinned by Task 2's few-samples test.
5. **A missing or damaged settings file.** Expect `load_settings` to return `None` with a warning, not a crash. Pinned by Task 3's round-trip test.

## File Structure

| File | Responsibility |
|---|---|
| `src/fpred/models/goals.py`, `src/fpred/evaluate/replay.py` | Modify: `prior_strength` parameter |
| `src/fpred/evaluate/outcomes.py` | Create: binary market outcomes, moved out of `report.py` so calibration can use them |
| `src/fpred/models/calibration.py` | Create: `Platt`, `fit_platt`, `fit_calibrations`, `apply_calibrations` |
| `src/fpred/evaluate/tuning.py` | Create: `tune`, `GoalsSettings`, `save_settings`, `load_settings` |
| `src/fpred/evaluate/report.py` | Modify: use `outcomes.py`; label text from the spec |
| `src/fpred/config.py` | Modify: `Paths.goals_settings` |
| `src/fpred/cli.py` | Modify: `fpred tune` |

---

### Task 1: Prior strength as a setting, plus two leftovers from the review

**Files:**
- Modify: `src/fpred/models/goals.py`, `src/fpred/evaluate/replay.py`, `pyproject.toml` (`uv add numpy`, review M4), `README.md` (review M5)
- Test: `tests/models/test_goals.py`, `tests/evaluate/test_replay.py`

**Interfaces:**
- Produces:
  - `fit_goals(matches, as_of, xi=0.0019, prior_strength: float = PRIOR_STRENGTH) -> GoalsParams`
  - `replay(conn, competition, seasons, xi=0.0019, window_days=1095, min_training=MIN_TRAINING_MATCHES, prior_strength: float = PRIOR_STRENGTH) -> pd.DataFrame`

- [ ] **Step 1: Write the failing tests**

```python
def test_stronger_prior_pulls_ratings_together() -> None:
    df = as_training(simulate_league(seasons=3)[0])
    loose = fit_goals(df, as_of=date(2023, 7, 1), prior_strength=0.5).attack
    tight = fit_goals(df, as_of=date(2023, 7, 1), prior_strength=50.0).attack
    assert max(tight.values()) - min(tight.values()) < max(loose.values()) - min(loose.values())
```

In `tests/evaluate/test_replay.py`, add `test_replay_passes_the_prior_strength_on`: replay `"2022-23"` of `simulate_league(seasons=3)` with `prior_strength=0.5` and with `50.0`. Assert the two `home` columns differ.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/models tests/evaluate/test_replay.py -q`
Expected: FAIL with `TypeError: ... unexpected keyword argument 'prior_strength'`

- [ ] **Step 3: Add the parameter, passing it through `replay` to `fit_goals`**

Then run `uv add numpy`. In `README.md`, replace "Rows that fail the quality checks are left out and listed in the output." with: "Rows with a missing or impossible result are left out; impossible stats are blanked and the result is kept. Every issue is listed in the output."

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock README.md src/fpred tests
git commit -m "feat: prior strength is a setting; declare numpy; README matches the quality rules"
```

---

### Task 2: Market outcomes and per-market calibration

**Files:**
- Create: `src/fpred/evaluate/outcomes.py`, `src/fpred/models/calibration.py`
- Modify: `src/fpred/evaluate/report.py` (import the outcomes instead of defining `_BINARY`)
- Test: `tests/models/test_calibration.py`; the existing `tests/evaluate/test_report.py` must keep passing unchanged

**Interfaces:**
- Produces (`outcomes.py`):
  - `BINARY_MARKETS: tuple[str, ...]` = the nine markets in today's `_BINARY`, same order
  - `usable_rows(predictions: pd.DataFrame, market: str) -> pd.DataFrame`: rows that can be scored. Half-time markets need both half-time goals; markets missing from `predictions` give an empty frame.
  - `outcome(rows: pd.DataFrame, market: str) -> np.ndarray`: 0/1 per row, with the same rules as today's `_BINARY`
- Produces (`calibration.py`):
  - `@dataclass(frozen=True) class Platt: a: float; b: float; n: int` with `apply(p: np.ndarray) -> np.ndarray` = `sigmoid(a + b * logit(clip(p, 1e-6, 1 - 1e-6)))`
  - `IDENTITY = Platt(0.0, 1.0, 0)`; `MIN_SAMPLES = 200`
  - `fit_platt(p: np.ndarray, hit: np.ndarray) -> Platt`: maximum-likelihood logistic regression of `hit` on `logit(p)` (two parameters, `scipy.optimize.minimize`), over finite rows only. A tiny penalty `0.001 * (a**2 + (b - 1)**2)` keeps the fit finite when every outcome is the same. Returns `IDENTITY` below `MIN_SAMPLES`.
  - `CALIBRATED_MARKETS = BINARY_MARKETS`
  - `COMPLEMENTS = {"over_1.5": "under_1.5", "over_2.5": "under_2.5", "btts_yes": "btts_no", "h1_over_1.5": "h1_under_1.5", "either_half_over_2.5": "no_half_over_2.5", "home_any_half_over_2.5": "home_no_half_over_2.5", "away_any_half_over_2.5": "away_no_half_over_2.5"}`
  - `fit_calibrations(predictions: pd.DataFrame) -> dict[str, Platt]`: one per `CALIBRATED_MARKETS` entry, fitted on `usable_rows`
  - `apply_calibrations(predictions: pd.DataFrame, calibrations: dict[str, Platt]) -> pd.DataFrame`: a copy with each calibrated market replaced and its complement set to `1 - value`. It then enforces `over_1.5 >= over_2.5` (raise `over_1.5`, recompute `under_1.5`). Markets without a calibration are left unchanged.

- [ ] **Step 1: Write the failing tests**

```python
import numpy as np
import pandas as pd
import pytest

from fpred.models.calibration import (IDENTITY, Platt, apply_calibrations, fit_calibrations,
                                      fit_platt)

rng = np.random.default_rng(11)


def logit(p):
    return np.log(p / (1 - p))


def test_fit_recovers_an_overconfident_slope() -> None:
    p = rng.uniform(0.05, 0.95, 5000)
    truth = 1 / (1 + np.exp(-(0.4 + 0.5 * logit(p))))
    c = fit_platt(p, rng.random(5000) < truth)
    assert c.b == pytest.approx(0.5, abs=0.1) and c.a == pytest.approx(0.4, abs=0.15)


def test_well_calibrated_input_is_left_alone() -> None:
    p = rng.uniform(0.05, 0.95, 5000)
    c = fit_platt(p, rng.random(5000) < p)
    assert c.b == pytest.approx(1.0, abs=0.1) and c.a == pytest.approx(0.0, abs=0.1)


def test_too_few_samples_means_no_calibration() -> None:
    assert fit_platt(np.array([0.3, 0.6]), np.array([0, 1])) == IDENTITY


def test_zero_and_one_stay_inside_the_open_interval() -> None:
    out = Platt(0.2, 0.7, 500).apply(np.array([0.0, 1.0, np.nan]))
    assert np.isfinite(out[:2]).all() and (out[:2] > 0).all() and (out[:2] < 1).all()


def test_calibrated_markets_stay_consistent() -> None:
    df = pd.DataFrame({"over_1.5": [0.6], "under_1.5": [0.4],
                       "over_2.5": [0.7], "under_2.5": [0.3]})
    out = apply_calibrations(df, {"over_1.5": IDENTITY, "over_2.5": IDENTITY})
    assert out["over_1.5"].iloc[0] == pytest.approx(0.7)
    assert out["under_1.5"].iloc[0] == pytest.approx(0.3)
    assert (out["over_2.5"] + out["under_2.5"]).iloc[0] == pytest.approx(1)


def test_half_markets_are_fitted_only_on_rows_with_half_time_scores() -> None:
    n = 400
    df = pd.DataFrame({"match_id": range(n), "home_goals": [2] * n, "away_goals": [1] * n,
                       "ht_home_goals": [1] * (n // 2) + [None] * (n // 2),
                       "ht_away_goals": [1] * (n // 2) + [None] * (n // 2),
                       "h1_over_1.5": rng.uniform(0.2, 0.8, n)})
    assert fit_calibrations(df)["h1_over_1.5"].n == n // 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/models/test_calibration.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.models.calibration'`

- [ ] **Step 3: Implement `outcomes.py`, switch `report.py` to it, then `calibration.py`**

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS, including the unchanged report tests

- [ ] **Step 5: Commit**

```bash
git add src/fpred tests
git commit -m "feat: per-market Platt calibration with consistent complements"
```

---

### Task 3: Tuning on older seasons, confirmed on recent ones, saved settings

**Files:**
- Create: `src/fpred/evaluate/tuning.py`
- Modify: `src/fpred/config.py` (`Paths.goals_settings = data / "goals_settings.json"`), `src/fpred/evaluate/report.py` (`BEATS = "tested: beats guessing"`), `tests/evaluate/test_report.py` (the verdict assertion now expects that text), `tests/test_config.py` (one new assertion)
- Test: `tests/evaluate/test_tuning.py`

**Interfaces:**
- Consumes: `replay` (Task 1); `fit_calibrations`, `apply_calibrations`, `Platt` (Task 2); `build_report`, `ReplayReport` (Phase 2); `benchmark_odds` (Phase 2).
- Produces:
  - `PRIOR_GRID: tuple[float, ...] = (0.5, 1.0, 2.0, 3.0, 5.0, 10.0)`
  - `@dataclass(frozen=True) class GoalsSettings: prior_strength: float; calibrations: dict[str, Platt]; verdicts: dict[str, str]; tuning_seasons: list[str]; test_seasons: list[str]; created_utc: str`
  - `@dataclass(frozen=True) class TuningResult: settings: GoalsSettings; by_strength: dict[float, float]; before: ReplayReport; after: ReplayReport`
  - `tune(conn, competition: str, tuning_seasons: list[str], test_seasons: list[str], now: datetime, grid: tuple[float, ...] = PRIOR_GRID) -> TuningResult`:
    1. For each strength, replay `tuning_seasons` and record the 1X2 log loss in `by_strength`. Choose the lowest; on a tie, the smaller strength.
    2. Call `fit_calibrations` on the step-1 replay for the chosen strength (keep each strength's replay; don't replay again).
    3. Replay `test_seasons` at the chosen strength. `before` = `build_report(raw)`, `after` = `build_report(apply_calibrations(raw))`, both with `benchmark_odds` for the test seasons.
    4. `verdicts` = `market -> verdict` from `after.summary`.
  - `save_settings(settings: GoalsSettings, path: Path) -> None` (JSON) and `load_settings(path: Path) -> GoalsSettings | None` (`None` plus a logged warning if the file is missing or unreadable)

- [ ] **Step 1: Write the failing tests**

```python
from datetime import datetime, timezone

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.evaluate.tuning import load_settings, save_settings, tune
from fpred.models.calibration import CALIBRATED_MARKETS
from tests.synthetic import simulate_league

NOW = datetime(2026, 11, 9, tzinfo=timezone.utc)
TUNING, TEST, GRID = ["2020-21", "2021-22"], ["2022-23"], (0.5, 5.0)


def league_db(path, df):
    conn = connect(path / "t.db"); init_db(conn)
    upsert_matches(conn, df, "football_data_uk", NOW)
    return conn


def test_tuning_never_looks_at_the_test_seasons(tmp_path) -> None:
    df = simulate_league(seasons=6, start_year=2017)[0]
    first = tune(league_db(tmp_path / "a", df), "E0", TUNING, TEST, NOW, grid=GRID)
    test_rows = df.season == "2022-23"
    df.loc[test_rows, "home_goals"] = df.loc[test_rows, "home_goals"] + 3
    second = tune(league_db(tmp_path / "b", df), "E0", TUNING, TEST, NOW, grid=GRID)
    assert first.settings.prior_strength == second.settings.prior_strength
    assert first.settings.calibrations == second.settings.calibrations


def test_lowest_tuning_log_loss_wins_and_every_market_gets_a_verdict(tmp_path) -> None:
    r = tune(league_db(tmp_path, simulate_league(seasons=6, start_year=2017)[0]),
             "E0", TUNING, TEST, NOW, grid=GRID)
    assert r.settings.prior_strength == min(r.by_strength, key=r.by_strength.get)
    assert {"1X2", *CALIBRATED_MARKETS} - {"h1_over_1.5", "either_half_over_2.5",
                                           "home_any_half_over_2.5",
                                           "away_any_half_over_2.5"} <= set(r.settings.verdicts)
    assert set(r.settings.verdicts.values()) <= {"tested: beats guessing", "not reliable yet"}


def test_settings_round_trip_and_bad_files(tmp_path) -> None:
    r = tune(league_db(tmp_path, simulate_league(seasons=6, start_year=2017)[0]),
             "E0", TUNING, TEST, NOW, grid=GRID)
    path = tmp_path / "goals_settings.json"
    save_settings(r.settings, path)
    assert load_settings(path) == r.settings
    assert load_settings(tmp_path / "missing.json") is None
    path.write_text("{not json")
    assert load_settings(path) is None
```

(The simulated league has no half-time scores, so half markets get no verdict there.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/evaluate/test_tuning.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'fpred.evaluate.tuning'`

- [ ] **Step 3: Implement `tuning.py`, `Paths.goals_settings` and the new label text**

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add src/fpred tests
git commit -m "feat: tune prior strength and calibrations on older seasons; save honest market labels"
```

---

### Task 4: `fpred tune`, the tuning report, and the real run

**Files:**
- Modify: `src/fpred/cli.py`, `src/fpred/evaluate/report.py` (add `write_tuning_report`), `README.md`, `docs/superpowers/specs/2026-11-07-football-predictor-design.md` (results line under step 2b)
- Test: `tests/test_cli.py` (one new test), `tests/evaluate/test_report.py` (one new test)

**Interfaces:**
- Consumes: `tune`, `save_settings` (Task 3); `last_n_seasons` (pipeline); `season_label`.
- Produces:
  - `write_tuning_report(result: TuningResult, path: Path) -> None`. Markdown with `# Tuning report`; the chosen strength and a table of 1X2 log loss per strength (tuning seasons); a table with each market's test-season log loss before and after calibration, the average-guess baseline and the verdict; and the calibration numbers (`a`, `b`, `n`) per market.
  - CLI: `fpred tune --competition E0 --test-seasons 4 --tuning-seasons 3`. Test seasons are the last `--test-seasons` seasons; tuning seasons are the `--tuning-seasons` seasons just before them. It writes `data/goals_settings.json` and `reports/tuning_E0.md`. It prints the chosen strength (`prior strength: ...`), a market / log loss / baseline / verdict table, and both paths, then returns 0. If either set of seasons has no matches, it prints why and returns 1.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli.py`: load `simulate_league(seasons=6, start_year=2021)` into the database at `get_paths(tmp_path).db`. Run `main(["tune", "--test-seasons", "1", "--tuning-seasons", "2"], paths=..., today=date(2026, 11, 9))`. Assert:
- the exit code is 0;
- `paths.goals_settings` and `tmp_path / "reports" / "tuning_E0.md"` both exist;
- `"prior strength"` appears in the output.

`tests/evaluate/test_report.py`: build a `TuningResult` by hand from the existing `predictions()` and `odds()` helpers (`after = before = build_report(...)`, `by_strength={0.5: 1.0, 1.0: 0.9}`). Assert the written file starts with `# Tuning report` and contains `| 1.0 |`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_cli.py tests/evaluate/test_report.py -q`
Expected: FAIL (no `tune` command; no `write_tuning_report`)

- [ ] **Step 3: Implement `write_tuning_report` and the `tune` command; add a "Tune the model" section to `README.md`**

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all PASS

- [ ] **Step 5: The real run**

Run: `uv run fpred tune`
Expected:
- tuning on 2020-21 to 2022-23 and testing on 2023-24 to 2026-27;
- a chosen strength from the grid, and a verdict for every market;
- `data/goals_settings.json` and `reports/tuning_E0.md` written.

Report every market's before/after numbers and verdict to the owner, including any that stay "not reliable yet". Don't change the grid or the seasons to improve the test-season numbers: that would be tuning on the test seasons. Add the results to the spec under step 2b.

- [ ] **Step 6: Commit**

```bash
git add src/fpred tests README.md docs/superpowers/specs
git commit -m "feat: fpred tune writes calibrated settings and honest market labels"
```
