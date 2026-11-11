"""The replay report: the model scored against results, and against bookmaker odds."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from fpred.evaluate.metrics import brier, calibration_table, implied_probabilities, log_loss
from fpred.evaluate.outcomes import BINARY_MARKETS, half_time_goals, outcome, usable_rows

if TYPE_CHECKING:  # tuning imports this module, so import its types for checking only
    from fpred.evaluate.tuning import TuningResult

SUMMARY_COLUMNS = ["market", "matches", "invalid", "model_log_loss", "base_log_loss", "edge",
                   "edge_se", "verdict", "model_brier", "book_matches", "book_log_loss_model",
                   "book_log_loss", "book_brier_model", "book_brier"]
BEATS = "tested: beats guessing"
NOT_YET = "not reliable yet"
_CLIP = 1e-12


def _per_match_losses(probs: np.ndarray, outcomes: np.ndarray) -> np.ndarray:
    return -np.log(np.clip(probs[np.arange(len(outcomes)), outcomes], _CLIP, 1.0))


def edge_over_guessing(probs: np.ndarray, outcomes: np.ndarray) -> tuple[float, float, float]:
    """(baseline log loss, edge, its standard error).

    The baseline always guesses how often each outcome happened. The edge is the average, per
    match, of the model's loss minus the baseline's loss: negative means the model is better.
    """
    freq = np.bincount(outcomes, minlength=probs.shape[1]) / len(outcomes)
    guess = np.tile(freq, (len(outcomes), 1))
    diff = _per_match_losses(probs, outcomes) - _per_match_losses(guess, outcomes)
    se = float(np.std(diff, ddof=1) / np.sqrt(len(diff))) if len(diff) > 1 else np.nan
    return log_loss(guess, outcomes), float(np.mean(diff)), se


def verdict_from_edge(edge: float, edge_se: float) -> str:
    """"Tested" only if the edge is clearly bigger than its noise: edge + 2 x SE below zero."""
    return BEATS if np.isfinite(edge_se) and edge + 2 * edge_se < 0 else NOT_YET


@dataclass(frozen=True)
class ReplayReport:
    summary: pd.DataFrame
    calibration: dict[str, pd.DataFrame]
    little_data: int = 0  # predictions involving a team with little data


def _three_way(home: pd.Series, away: pd.Series) -> np.ndarray:
    return np.where(home > away, 0, np.where(home == away, 1, 2))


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
                              "edge": np.nan, "edge_se": np.nan,
                              "verdict": "no data", "model_brier": np.nan, "book_matches": 0,
                              "book_log_loss_model": np.nan, "book_log_loss": np.nan,
                              "book_brier_model": np.nan, "book_brier": np.nan}
    if len(outcomes) == 0:
        return row
    base, edge, edge_se = edge_over_guessing(probs, outcomes)
    row.update(model_log_loss=log_loss(probs, outcomes), base_log_loss=base, edge=edge,
               edge_se=edge_se, model_brier=brier(probs, outcomes),
               verdict=verdict_from_edge(edge, edge_se))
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
        outcomes = _three_way(*half_time_goals(ht))
        probs = ht[["ht_home", "ht_draw", "ht_away"]].to_numpy(dtype=float)
        rows.append(_score("HT 1X2", probs, outcomes, ht.match_id, None))
        calibration["ht_home"] = calibration_table(probs[:, 0], outcomes == 0)

    over_book = _book_probabilities(odds, "OU2.5", ["under", "over"])
    for market in BINARY_MARKETS:
        rows_used = usable_rows(predictions, market)
        if rows_used.empty:
            continue
        p = rows_used[market].to_numpy(dtype=float)
        outcomes = outcome(rows_used, market)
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


def tuning_table(result: TuningResult) -> pd.DataFrame:
    """Per market on the test seasons: log loss before and after calibration, baseline, verdict."""
    before = result.before.summary.set_index("market")
    after = result.after.summary.set_index("market")
    rows = []
    for market in after.index:
        rows.append({
            "market": market,
            "matches": int(after.loc[market, "matches"]),
            "before": float(before.loc[market, "model_log_loss"]) if market in before.index
            else np.nan,
            "after": float(after.loc[market, "model_log_loss"]),
            "guess_average": float(after.loc[market, "base_log_loss"]),
            "edge": float(after.loc[market, "edge"]),
            "edge_se": float(after.loc[market, "edge_se"]),
            "bookmakers": float(after.loc[market, "book_log_loss"]),
            "verdict": after.loc[market, "verdict"],
        })
    return pd.DataFrame(rows)


def write_tuning_report(result: TuningResult, path: Path) -> None:
    """Write the tuning report as Markdown."""
    settings = result.settings
    strengths = pd.DataFrame({"prior_strength": [str(s) for s in result.by_strength],
                              "1X2_log_loss": list(result.by_strength.values())})
    calibrations = pd.DataFrame([{"market": m, "a": c.a, "b": c.b, "fitted_on": c.n,
                                  "evidence": c.deviance_drop,
                                  "applied": "yes" if (c.a, c.b) != (0.0, 1.0) else "no"}
                                 for m, c in settings.calibrations.items()])
    parts = [
        "# Tuning report",
        "",
        f"Settings were chosen on {', '.join(settings.tuning_seasons)} only and judged on "
        f"{', '.join(settings.test_seasons)}, which played no part in choosing them. "
        f"Chosen prior strength: {settings.prior_strength}. Created {settings.created_utc}.",
        "",
        "## Prior strength (tuning seasons, 1X2 log loss, lower is better)",
        "",
        markdown_table(strengths),
        "",
        "## Test seasons: before and after calibration",
        "",
        "Lower log loss is better. `edge` is the model's average loss per match minus that of "
        "always guessing the average (negative = better), and `edge_se` its noise. A market is "
        "\"tested: beats guessing\" only if edge + 2 x edge_se is below zero, so a small edge "
        "that could be luck stays \"not reliable yet\". Beating guessing is not beating the "
        "bookmakers: compare the bookmakers column. These test seasons have been looked at "
        "during development; the real confirmation is the one-month test on frozen predictions.",
        "",
        markdown_table(tuning_table(result)),
        "",
        "## Calibrations (fitted on the tuning seasons)",
        "",
        "Calibrated chance = sigmoid(a + b x logit(chance)). b below 1 means the raw model was "
        "over-confident. A correction is applied only if its evidence (deviance drop against no "
        "correction) is above 5.99, the 5% level; otherwise a = 0, b = 1 and nothing changes. "
        "fitted_on 0 means too few examples.",
        "",
        markdown_table(calibrations),
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")
