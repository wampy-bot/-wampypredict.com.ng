"""Checks every loaded match row before it reaches the database.

Errors (impossible values, no result) remove the row; warnings (duplicates, missing stats)
keep it. Every issue is reported, never silently fixed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

from fpred.sources.base import INT_COLUMNS

MATCH_KEY: tuple[str, ...] = ("competition", "season", "match_date", "home_team", "away_team")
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


def _error_rules(df: pd.DataFrame) -> dict[str, pd.Series]:
    return {
        "no_team": _blank(df["home_team"]) | _blank(df["away_team"]),
        "no_result": df["home_goals"].isna() | df["away_goals"].isna(),
        "negative_value": _flag(df[list(INT_COLUMNS)] < 0),
        "sot_above_shots": _flag(df["home_sot"] > df["home_shots"])
        | _flag(df["away_sot"] > df["away_shots"]),
        "ht_above_ft": _flag(df["ht_home_goals"] > df["home_goals"])
        | _flag(df["ht_away_goals"] > df["away_goals"]),
    }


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
    for kind, mask in _error_rules(df).items():
        for _, row in df[mask].iterrows():
            issues.append(QualityIssue("error", kind, _label(row), "row not loaded"))
        failed |= mask

    clean = df[~failed]
    missing = clean[list(STAT_COLUMNS)].isna()
    for index, row in clean[missing.any(axis=1)].iterrows():
        gaps = ", ".join(c for c in STAT_COLUMNS if missing.at[index, c])
        issues.append(QualityIssue("warning", "missing_stats", _label(row), f"missing: {gaps}"))

    return QualityResult(clean=clean.reset_index(drop=True), issues=issues)
