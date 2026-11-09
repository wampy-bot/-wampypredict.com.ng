"""The replay report: the model scored against results, and against bookmaker odds."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from fpred.evaluate.metrics import brier, calibration_table, implied_probabilities, log_loss

SUMMARY_COLUMNS = ["market", "matches", "invalid", "model_log_loss", "base_log_loss", "verdict",
                   "model_brier", "book_matches", "book_log_loss_model", "book_log_loss",
                   "book_brier_model", "book_brier"]
BEATS = "beats guessing"
NOT_YET = "not reliable yet"


def _baseline_log_loss(outcomes: np.ndarray, classes: int) -> float:
    """Log loss of always predicting how often each outcome happened (no model at all)."""
    freq = np.bincount(outcomes, minlength=classes) / len(outcomes)
    return log_loss(np.tile(freq, (len(outcomes), 1)), outcomes)


@dataclass(frozen=True)
class ReplayReport:
    summary: pd.DataFrame
    calibration: dict[str, pd.DataFrame]
    little_data: int = 0  # predictions involving a team with little data


def _ht(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    return df["ht_home_goals"].astype(float), df["ht_away_goals"].astype(float)


def _three_way(home: pd.Series, away: pd.Series) -> np.ndarray:
    return np.where(home > away, 0, np.where(home == away, 1, 2))


# binary market -> (needs half-time score, did it happen?)
_BINARY: dict[str, tuple[bool, Callable[[pd.DataFrame], pd.Series]]] = {
    "over_1.5": (False, lambda d: d.home_goals + d.away_goals >= 2),
    "over_2.5": (False, lambda d: d.home_goals + d.away_goals >= 3),
    "btts_yes": (False, lambda d: (d.home_goals > 0) & (d.away_goals > 0)),
    "home_over_0.5": (False, lambda d: d.home_goals > 0),
    "away_over_0.5": (False, lambda d: d.away_goals > 0),
    "h1_over_1.5": (True, lambda d: _ht(d)[0] + _ht(d)[1] >= 2),
    "either_half_over_2.5": (True, lambda d: (_ht(d)[0] + _ht(d)[1] >= 3)
                             | (d.home_goals + d.away_goals - _ht(d)[0] - _ht(d)[1] >= 3)),
    "home_any_half_over_2.5": (True, lambda d: (_ht(d)[0] >= 3) | (d.home_goals - _ht(d)[0] >= 3)),
    "away_any_half_over_2.5": (True, lambda d: (_ht(d)[1] >= 3) | (d.away_goals - _ht(d)[1] >= 3)),
}


def _book_probabilities(odds: pd.DataFrame, market: str, selections: list[str]) -> pd.DataFrame:
    """match_id -> margin-free bookmaker probabilities, one column per selection."""
    rows = odds[odds["market"] == market]
    if rows.empty:
        return pd.DataFrame(columns=selections)
    prices = rows.pivot_table(index="match_id", columns="selection", values="price").dropna()
    prices = prices.reindex(columns=selections).dropna()
    probs = prices.apply(lambda r: pd.Series(implied_probabilities(r.tolist()), index=selections),
                         axis=1)
    return probs


def _score(name: str, probs: np.ndarray, outcomes: np.ndarray, match_ids: pd.Series,
           book: pd.DataFrame | None) -> dict[str, object]:
    valid = np.isfinite(probs).all(axis=1)
    invalid = int((~valid).sum())
    probs, outcomes = probs[valid], outcomes[valid]
    match_ids = pd.Series(match_ids.to_numpy()[valid])
    row: dict[str, object] = {"market": name, "matches": len(outcomes), "invalid": invalid,
                              "model_log_loss": np.nan, "base_log_loss": np.nan,
                              "verdict": "no data", "model_brier": np.nan, "book_matches": 0,
                              "book_log_loss_model": np.nan, "book_log_loss": np.nan,
                              "book_brier_model": np.nan, "book_brier": np.nan}
    if len(outcomes) == 0:
        return row
    model, base = log_loss(probs, outcomes), _baseline_log_loss(outcomes, probs.shape[1])
    row.update(model_log_loss=model, base_log_loss=base, model_brier=brier(probs, outcomes),
               verdict=BEATS if model < base else NOT_YET)
    if book is not None and not book.empty:
        has_odds = match_ids.isin(book.index).to_numpy()
        if has_odds.any():
            book_probs = book.loc[match_ids[has_odds]].to_numpy(dtype=float)
            row.update(book_matches=int(has_odds.sum()),
                       book_log_loss_model=log_loss(probs[has_odds], outcomes[has_odds]),
                       book_log_loss=log_loss(book_probs, outcomes[has_odds]),
                       book_brier_model=brier(probs[has_odds], outcomes[has_odds]),
                       book_brier=brier(book_probs, outcomes[has_odds]))
    return row


def build_report(predictions: pd.DataFrame, odds: pd.DataFrame) -> ReplayReport:
    """Score each market the predictions contain; bookmakers only where odds exist."""
    rows, calibration = [], {}
    has_ht = ({"ht_home_goals", "ht_away_goals"} <= set(predictions.columns)
              and predictions[["ht_home_goals", "ht_away_goals"]].notna().all(axis=1))

    if {"home", "draw", "away"} <= set(predictions.columns) and not predictions.empty:
        outcomes = _three_way(predictions.home_goals, predictions.away_goals)
        probs = predictions[["home", "draw", "away"]].to_numpy(dtype=float)
        rows.append(_score("1X2", probs, outcomes, predictions.match_id,
                           _book_probabilities(odds, "1X2", ["H", "D", "A"])))
        calibration["home"] = calibration_table(probs[:, 0], outcomes == 0)

    if isinstance(has_ht, pd.Series) and has_ht.any() and {"ht_home", "ht_draw", "ht_away"} <= set(
            predictions.columns):
        ht = predictions[has_ht]
        outcomes = _three_way(*_ht(ht))
        probs = ht[["ht_home", "ht_draw", "ht_away"]].to_numpy(dtype=float)
        rows.append(_score("HT 1X2", probs, outcomes, ht.match_id, None))
        calibration["ht_home"] = calibration_table(probs[:, 0], outcomes == 0)

    over_book = _book_probabilities(odds, "OU2.5", ["under", "over"])
    for market, (needs_ht, happened) in _BINARY.items():
        if market not in predictions.columns:
            continue
        rows_used = predictions
        if needs_ht:
            if not isinstance(has_ht, pd.Series) or not has_ht.any():
                continue
            rows_used = predictions[has_ht]
        p = rows_used[market].to_numpy(dtype=float)
        outcomes = happened(rows_used).to_numpy(dtype=int)
        probs = np.column_stack([1 - p, p])
        rows.append(_score(market, probs, outcomes, rows_used.match_id,
                           over_book if market == "over_2.5" else None))
        calibration[market] = calibration_table(p, outcomes)

    little_data = 0
    if {"home_known", "away_known"} <= set(predictions.columns):
        known = predictions["home_known"].astype(bool) & predictions["away_known"].astype(bool)
        little_data = int((~known).sum())
    return ReplayReport(summary=pd.DataFrame(rows, columns=SUMMARY_COLUMNS),
                        calibration=calibration, little_data=little_data)


def _cell(value: object) -> str:
    if isinstance(value, float):
        return "-" if np.isnan(value) else f"{value:.3f}"
    return str(value)


def markdown_table(df: pd.DataFrame) -> str:
    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    lines += ["| " + " | ".join(_cell(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines)


def write_report(report: ReplayReport, path: Path) -> None:
    """Write the report as Markdown."""
    parts = [
        "# Replay report",
        "",
        "Lower log loss and Brier score are better. Every prediction used only matches played "
        "before it. `base_log_loss` is what you'd score by always guessing how often each "
        "outcome happened, with no model at all; a market whose model log loss is not below it "
        f"has no real skill yet, so its `verdict` says \"{NOT_YET}\". `invalid` counts predictions "
        "that weren't valid numbers (left out of the scores). "
        f"{report.little_data} predictions involved a team with little data (fewer than 10 "
        "matches in the training window). The bookmaker columns use average odds (closing odds where available) with "
        "the bookmaker's margin removed, and are scored on the matches that had odds; "
        "`book_*_model` is the model scored on exactly those matches.",
        "",
        "## Summary",
        "",
        markdown_table(report.summary),
    ]
    for market, table in report.calibration.items():
        parts += ["", f"## Calibration: {market}", "",
                  "When the model said a chance in this range, how often did it happen?", "",
                  markdown_table(table)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")
