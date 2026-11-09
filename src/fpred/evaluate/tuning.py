"""Choose the goals model's settings on older seasons, then confirm them on recent ones.

1. For each prior strength in the grid, replay the tuning seasons; keep the strength with the
   lowest 1X2 log loss (ties: the smaller strength).
2. Fit one calibration per yes/no market on that same tuning replay.
3. Replay the test seasons with the chosen strength, apply the calibrations, and score them.
   The verdicts ("tested: beats guessing" / "not reliable yet") come from these test seasons.

Nothing about the test seasons feeds back into a setting, so the test stays honest.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from fpred.db.odds import benchmark_odds
from fpred.evaluate.replay import replay
from fpred.evaluate.report import ReplayReport, build_report
from fpred.models.calibration import Platt, apply_calibrations, fit_calibrations

log = logging.getLogger(__name__)

PRIOR_GRID: tuple[float, ...] = (0.5, 1.0, 2.0, 3.0, 5.0, 10.0)
_NO_ODDS = pd.DataFrame(columns=["match_id", "market", "selection", "price"])


@dataclass(frozen=True)
class GoalsSettings:
    prior_strength: float
    calibrations: dict[str, Platt]
    verdicts: dict[str, str]
    tuning_seasons: list[str]
    test_seasons: list[str]
    created_utc: str


@dataclass(frozen=True)
class TuningResult:
    settings: GoalsSettings
    by_strength: dict[float, float]  # 1X2 log loss on the tuning seasons
    before: ReplayReport             # test seasons, raw model
    after: ReplayReport              # test seasons, calibrated


def _one_x_two_log_loss(predictions: pd.DataFrame) -> float:
    summary = build_report(predictions, _NO_ODDS).summary.set_index("market")
    return float(summary.loc["1X2", "model_log_loss"])


def tune(conn: sqlite3.Connection, competition: str, tuning_seasons: list[str],
         test_seasons: list[str], now: datetime,
         grid: tuple[float, ...] = PRIOR_GRID) -> TuningResult:
    """Choose strength and calibrations on ``tuning_seasons``; judge them on ``test_seasons``."""
    replays = {s: replay(conn, competition, tuning_seasons, prior_strength=s) for s in grid}
    if any(r.empty for r in replays.values()):
        raise ValueError(f"no {competition} matches to replay in {tuning_seasons}")
    by_strength = {s: _one_x_two_log_loss(replays[s]) for s in grid}
    best = min(grid, key=lambda s: (by_strength[s], s))
    log.info("prior strength %s chosen on %s (1X2 log loss %.4f)",
             best, ", ".join(tuning_seasons), by_strength[best])
    calibrations = fit_calibrations(replays[best])

    test = replay(conn, competition, test_seasons, prior_strength=best)
    if test.empty:
        raise ValueError(f"no {competition} matches to replay in {test_seasons}")
    odds = benchmark_odds(conn, competition, test_seasons)
    before = build_report(test, odds)
    after = build_report(apply_calibrations(test, calibrations), odds)
    verdicts = {m: v for m, v in zip(after.summary["market"], after.summary["verdict"])
                if v != "no data"}
    settings = GoalsSettings(
        prior_strength=best, calibrations=calibrations, verdicts=verdicts,
        tuning_seasons=list(tuning_seasons), test_seasons=list(test_seasons),
        created_utc=now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    return TuningResult(settings=settings, by_strength=by_strength, before=before, after=after)


def save_settings(settings: GoalsSettings, path: Path) -> None:
    data = asdict(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_settings(path: Path) -> GoalsSettings | None:
    """The saved settings, or ``None`` (with a warning) if the file is missing or unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return GoalsSettings(
            prior_strength=float(data["prior_strength"]),
            calibrations={m: Platt(**c) for m, c in data["calibrations"].items()},
            verdicts=dict(data["verdicts"]),
            tuning_seasons=list(data["tuning_seasons"]),
            test_seasons=list(data["test_seasons"]),
            created_utc=str(data["created_utc"]),
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("goals settings at %s not usable (%s); run: uv run fpred tune", path, exc)
        return None
