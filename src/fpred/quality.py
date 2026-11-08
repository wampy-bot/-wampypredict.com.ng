"""Checks every loaded match row before it reaches the database.

Result problems (no team, no result, negative goals, half-time above full-time) remove the row.
Stat problems (negative counts, shots on target above shots) keep the row and its result but
blank the impossible numbers. Duplicates and missing stats are warnings. Every issue is
reported, never silently fixed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

from fpred.sources.base import INT_COLUMNS

MATCH_KEY: tuple[str, ...] = ("competition", "season", "match_date", "home_team", "away_team")
GOAL_COLUMNS: tuple[str, ...] = ("home_goals", "away_goals", "ht_home_goals", "ht_away_goals")
STAT_COLUMNS: tuple[str, ...] = (
    "home_shots", "away_shots", "home_sot", "away_sot", "home_fouls", "away_fouls",
    "home_corners", "away_corners", "home_yellows", "away_yellows", "home_reds", "away_reds",
)


@dataclass(frozen=True)
class QualityIssue:
    level: Literal["error", "warning"]
    kind: str
    row: str
    detail: str


@dataclass(frozen=True)
class QualityResult:
    clean: pd.DataFrame
    issues: list[QualityIssue]


def _label(row: pd.Series) -> str:
    return f"{row.competition} {row.season} {row.match_date} {row.home_team} v {row.away_team}"


def _flag(mask: pd.Series | pd.DataFrame) -> pd.Series:
    """Comparisons with missing values give NA; NA means 'not proven wrong'."""
    filled = mask.fillna(False).astype(bool)
    return filled.any(axis=1) if isinstance(filled, pd.DataFrame) else filled


def _blank(values: pd.Series) -> pd.Series:
    return values.isna() | values.astype(object).fillna("").astype(str).str.strip().eq("")


def _result_errors(df: pd.DataFrame) -> dict[str, pd.Series]:
    return {
        "no_team": _blank(df["home_team"]) | _blank(df["away_team"]),
        "no_result": df["home_goals"].isna() | df["away_goals"].isna(),
        "negative_value": _flag(df[list(GOAL_COLUMNS)] < 0),
        "ht_above_ft": _flag(df["ht_home_goals"] > df["home_goals"])
        | _flag(df["ht_away_goals"] > df["away_goals"]),
    }


def _blank_impossible_stats(df: pd.DataFrame, issues: list[QualityIssue]) -> pd.DataFrame:
    """Blank negative counts and shots-on-target above shots; keep the row and its result."""
    df = df.copy()
    counts = [c for c in INT_COLUMNS if c not in GOAL_COLUMNS]
    negative = df[counts].lt(0).fillna(False).astype(bool)
    for index in df.index[negative.any(axis=1)]:
        columns = [c for c in counts if negative.at[index, c]]
        issues.append(QualityIssue("warning", "negative_value", _label(df.loc[index]),
                                   f"blanked: {', '.join(columns)}"))
        df.loc[index, columns] = pd.NA
    for side in ("home", "away"):
        pair = [f"{side}_shots", f"{side}_sot"]
        bad = _flag(df[f"{side}_sot"] > df[f"{side}_shots"])
        for index in df.index[bad]:
            issues.append(QualityIssue("warning", "sot_above_shots", _label(df.loc[index]),
                                       f"blanked: {', '.join(pair)}"))
        df.loc[bad, pair] = pd.NA
    return df


def check_matches(df: pd.DataFrame) -> QualityResult:
    """Split ``df`` (canonical match table) into clean rows and reported issues."""
    df = df.reset_index(drop=True)
    issues: list[QualityIssue] = []

    duplicated = df.duplicated(subset=list(MATCH_KEY), keep="last")
    for _, row in df[duplicated].iterrows():
        issues.append(QualityIssue("warning", "duplicate", _label(row),
                                   "appears more than once; the last copy was kept"))
    df = df[~duplicated]

    failed = pd.Series(False, index=df.index)
    for kind, mask in _result_errors(df).items():
        for _, row in df[mask].iterrows():
            issues.append(QualityIssue("error", kind, _label(row), "row not loaded"))
        failed |= mask

    kept = df[~failed]
    missing = kept[list(STAT_COLUMNS)].isna()  # measured before we blank anything ourselves
    for index, row in kept[missing.any(axis=1)].iterrows():
        gaps = ", ".join(c for c in STAT_COLUMNS if missing.at[index, c])
        issues.append(QualityIssue("warning", "missing_stats", _label(row), f"missing: {gaps}"))
    clean = _blank_impossible_stats(kept, issues)

    return QualityResult(clean=clean.reset_index(drop=True), issues=issues)
