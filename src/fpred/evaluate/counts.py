"""Testing the count markets on past seasons, the same honest way as the goals model.

1. For each statistic, replay the tuning seasons with every shrink value in the grid and keep the
   one whose predicted spread fits the real totals best (lowest log loss).
2. Replay the test seasons with that shrink. Each statistic gets one verdict: the chance the
   model gave to the total that really happened, against always guessing how often each total
   happened. It is "tested: beats guessing" only by the same rule as every other market
   (``verdict_from_edge``), and every line of that statistic shares the verdict. Judging each
   line separately would let a few lines pass by luck.

Every prediction uses matches strictly before the Monday of its week. Nothing about the test
seasons feeds back into a setting.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import nbinom, poisson

from fpred.evaluate.replay import MIN_TRAINING_MATCHES
from fpred.evaluate.report import NOT_YET, edge_over_guessing, markdown_table, verdict_from_edge
from fpred.evaluate.tuning import WINDOW_DAYS
from fpred.models.counts import (
    MIN_COUNT_MATCHES,
    SHRINK_GRID,
    STATS,
    fit_counts,
    stat_matches,
    window,
)

log = logging.getLogger(__name__)

COUNT_MODEL_VERSION = "count-ratios-v2"   # change whenever the count model changes
SCHEMA_VERSION = 1
REPLAY_COLUMNS = ["match_id", "match_date", "fitted_as_of", "stat", "shrink", "actual", "mean",
                  "size"]
LINE_COLUMNS = ["stat", "line", "matches", "happened", "edge", "edge_se"]
STAT_COLUMNS = ["stat", "matches", "model_log_loss", "base_log_loss", "edge", "edge_se", "verdict"]
_JUDGED = (0.05, 0.95)    # a line that nearly always (or never) happens is not judged
_CLIP = 1e-12


def count_fingerprint() -> dict[str, object]:
    return {"version": COUNT_MODEL_VERSION, "window_days": WINDOW_DAYS,
            "min_matches": MIN_COUNT_MATCHES}


@dataclass(frozen=True)
class CountSettings:
    competition: str
    shrinks: dict[str, float]
    verdicts: dict[str, str]          # statistic -> verdict, shared by all its lines
    tuning_seasons: list[str]
    test_seasons: list[str]
    created_utc: str
    model: dict[str, object]


@dataclass(frozen=True)
class CountTuning:
    settings: CountSettings
    by_shrink: pd.DataFrame           # stat, shrink, log_loss (tuning seasons)
    stats: pd.DataFrame               # STAT_COLUMNS (test seasons): the verdicts
    lines: pd.DataFrame               # LINE_COLUMNS (test seasons): for reading only


def replay_counts(conn: sqlite3.Connection, competition: str, seasons: list[str],
                  shrinks: dict[str, tuple[float, ...]],
                  window_days: int = WINDOW_DAYS) -> pd.DataFrame:
    """One row per match, statistic and shrink value: the real total and the predicted spread
    (``size`` is NaN where the spread is Poisson). The model is refitted every Monday."""
    everything = stat_matches(conn, competition)
    played = everything[everything["season"].isin(seasons)]
    if played.empty:
        return pd.DataFrame(columns=REPLAY_COLUMNS)
    dates = pd.to_datetime(played["match_date"])
    mondays = (dates - pd.to_timedelta(dates.dt.day_of_week, unit="D")).dt.date
    rows = []
    for monday in sorted(set(mondays)):
        week = played[(mondays == monday).to_numpy()]
        training = window(everything, monday, window_days)
        if len(training) < MIN_TRAINING_MATCHES:
            log.warning("only %d matches before %s; %d matches not predicted",
                        len(training), monday, len(week))
            continue
        for stat, values in shrinks.items():
            actual = (pd.to_numeric(week[f"home_{stat}"], errors="coerce")
                      + pd.to_numeric(week[f"away_{stat}"], errors="coerce"))
            for shrink in values:
                model = fit_counts(training, stat, shrink)
                if model is None:
                    continue
                for match, total in zip(week.itertuples(), actual):
                    if pd.isna(total):
                        continue
                    rows.append((match.match_id, match.match_date, monday.isoformat(), stat,
                                 shrink, int(total),
                                 sum(model.expected(match.home_team, match.away_team)),
                                 np.nan if model.size is None else model.size))
    return pd.DataFrame(rows, columns=REPLAY_COLUMNS)


def _spread(rows: pd.DataFrame):
    """(chance of exactly the real total, function line -> chance of going over it), per row."""
    mean = rows["mean"].to_numpy(dtype=float)
    size = rows["size"].to_numpy(dtype=float)
    actual = rows["actual"].to_numpy(dtype=int)
    plain = np.isnan(size)
    safe = np.where(plain, 1.0, size)

    def pick(poisson_value: np.ndarray, nbinom_value: np.ndarray) -> np.ndarray:
        return np.where(plain, poisson_value, nbinom_value)

    exact = pick(poisson.pmf(actual, mean), nbinom.pmf(actual, safe, safe / (safe + mean)))

    def over(line: float) -> np.ndarray:
        k = int(np.floor(line))
        return pick(poisson.sf(k, mean), nbinom.sf(k, safe, safe / (safe + mean)))

    return exact, over


def _log_loss(rows: pd.DataFrame) -> float:
    exact, _ = _spread(rows)
    return float(-np.mean(np.log(np.clip(exact, _CLIP, 1.0))))


def judge_stats(rows: pd.DataFrame) -> pd.DataFrame:
    """One verdict per statistic in ``rows`` (one shrink per statistic)."""
    out = []
    for stat, group in rows.groupby("stat", sort=False):
        actual = group["actual"].to_numpy(dtype=int)
        exact, _ = _spread(group)
        # only the column of the real total is read, so the other cells can stay empty
        probs = np.zeros((len(actual), int(actual.max()) + 1))
        probs[np.arange(len(actual)), actual] = exact
        base, edge, edge_se = edge_over_guessing(probs, actual)
        out.append((stat, len(actual), _log_loss(group), base, edge, edge_se,
                    verdict_from_edge(edge, edge_se)))
    return pd.DataFrame(out, columns=STAT_COLUMNS)


def judge_lines(rows: pd.DataFrame) -> pd.DataFrame:
    """Each "over" line against guessing, for reading in the report. Not used for verdicts."""
    out = []
    for stat, group in rows.groupby("stat", sort=False):
        actual = group["actual"].to_numpy(dtype=int)
        _, over = _spread(group)
        for k in range(int(actual.max()) + 1):
            line = k + 0.5
            hit = (actual > line).astype(int)
            happened = float(hit.mean())
            if not _JUDGED[0] <= happened <= _JUDGED[1]:
                continue
            p = over(line)
            _, edge, edge_se = edge_over_guessing(np.column_stack([1 - p, p]), hit)
            out.append((stat, line, len(hit), happened, edge, edge_se))
    return pd.DataFrame(out, columns=LINE_COLUMNS)


def tune_counts(conn: sqlite3.Connection, competition: str, tuning_seasons: list[str],
                test_seasons: list[str], now: datetime,
                grid: tuple[float, ...] = SHRINK_GRID) -> CountTuning:
    """Choose each statistic's shrink on ``tuning_seasons``; judge its lines on ``test_seasons``."""
    tuning = replay_counts(conn, competition, tuning_seasons, {stat: grid for stat in STATS})
    if tuning.empty:
        raise ValueError(f"no {competition} matches with count data to replay in {tuning_seasons}")
    by_shrink = pd.DataFrame(
        [(stat, shrink, _log_loss(group))
         for (stat, shrink), group in tuning.groupby(["stat", "shrink"], sort=True)],
        columns=["stat", "shrink", "log_loss"])
    shrinks = {}
    for stat, group in by_shrink.groupby("stat", sort=False):
        best = group.sort_values(["log_loss", "shrink"]).iloc[0]
        shrinks[str(stat)] = float(best["shrink"])
    test = replay_counts(conn, competition, test_seasons,
                         {stat: (shrink,) for stat, shrink in shrinks.items()})
    if test.empty:
        raise ValueError(f"no {competition} matches with count data to replay in {test_seasons}")
    stats = judge_stats(test)
    verdicts = {str(r.stat): str(r.verdict) for r in stats.itertuples()}
    settings = CountSettings(
        competition=competition, shrinks=shrinks, verdicts=verdicts,
        tuning_seasons=list(tuning_seasons), test_seasons=list(test_seasons),
        created_utc=now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        model=count_fingerprint())
    return CountTuning(settings, by_shrink, stats, judge_lines(test))


def save_count_settings(settings: CountSettings, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": SCHEMA_VERSION, **asdict(settings)}, indent=2),
                    encoding="utf-8")


def load_count_settings(path: Path, competition: str) -> CountSettings | None:
    """The saved count settings for ``competition`` and the current count model, else None."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        settings = CountSettings(
            competition=str(data["competition"]),
            shrinks={str(k): float(v) for k, v in data["shrinks"].items()},
            verdicts=dict(data["verdicts"]),
            tuning_seasons=list(data["tuning_seasons"]),
            test_seasons=list(data["test_seasons"]),
            created_utc=str(data["created_utc"]), model=dict(data["model"]))
        schema = data["schema_version"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("count settings at %s not usable (%s); run: uv run fpred tune-counts",
                    path, exc)
        return None
    if (schema != SCHEMA_VERSION or settings.competition != competition
            or settings.model != count_fingerprint()):
        log.warning("count settings at %s are for another league or model; "
                    "run: uv run fpred tune-counts", path)
        return None
    return settings


def count_verdict(settings: CountSettings | None, key: str) -> str:
    """The label for a count line such as ``corners_over_8.5``: its statistic's verdict."""
    if settings is None:
        return NOT_YET
    return settings.verdicts.get(key.partition("_")[0], NOT_YET)


def write_count_report(result: CountTuning, path: Path) -> None:
    settings = result.settings
    parts = [
        "# Count markets report", "",
        f"Shrink values were chosen on {', '.join(settings.tuning_seasons)} only and the lines "
        f"judged on {', '.join(settings.test_seasons)}. Created {settings.created_utc}.", "",
        "## Shrink (tuning seasons, lower log loss is better)", "",
        markdown_table(result.by_shrink), "",
        "## Verdicts on the test seasons", "",
        "One test per statistic: the chance the model gave to the total that really happened, "
        "against always guessing how often each total happened. `edge` is the model's average "
        "loss per match minus the guess's (negative = better) and `edge_se` its noise. A "
        "statistic is \"tested: beats guessing\" only if edge + 2 x edge_se is below zero, and "
        "all its lines share that label. There are no bookmaker odds for these markets in the "
        "free data, so beating guessing says nothing about beating a bookmaker.", "",
        markdown_table(result.stats), "",
        "## Line by line (for reading only, not used for the labels)", "",
        "`happened` is how often the total went over the line; `edge` and `edge_se` as above, "
        "for that one line.", "",
        markdown_table(result.lines),
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")
