"""Scoring probabilities against results. Lower log loss and Brier score are better."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

_CLIP = 1e-12


def implied_probabilities(prices: Sequence[float]) -> list[float]:
    """Bookmaker prices -> probabilities with the bookmaker's margin removed."""
    raw = [1.0 / p for p in prices]
    total = sum(raw)
    return [r / total for r in raw]


def log_loss(probs: np.ndarray, outcomes: np.ndarray) -> float:
    """Mean of -ln(probability given to what happened); ``probs`` is (n, k), ``outcomes`` indices."""
    chosen = np.clip(probs[np.arange(len(outcomes)), outcomes], _CLIP, 1.0)
    return float(-np.mean(np.log(chosen)))


def brier(probs: np.ndarray, outcomes: np.ndarray) -> float:
    """Mean over rows of the squared distance to what happened (0 is perfect)."""
    onehot = np.zeros_like(probs, dtype=float)
    onehot[np.arange(len(outcomes)), outcomes] = 1.0
    return float(np.mean(np.sum((probs - onehot) ** 2, axis=1)))


def calibration_table(p: np.ndarray, hit: np.ndarray, bins: int = 10) -> pd.DataFrame:
    """Per probability bucket: how many predictions, their average, and how often it happened.

    Predictions that aren't finite numbers are left out (the report counts them separately).
    """
    p, hit = np.asarray(p, dtype=float), np.asarray(hit, dtype=float)
    finite = np.isfinite(p)
    p, hit = p[finite], hit[finite]
    bucket = np.minimum((p * bins).astype(int), bins - 1)
    df = pd.DataFrame({"bucket": bucket, "p": p, "hit": np.asarray(hit, dtype=float)})
    table = df.groupby("bucket").agg(matches=("p", "size"), predicted=("p", "mean"),
                                     observed=("hit", "mean")).reset_index()
    table["bucket"] = [f"{b / bins:.0%}-{(b + 1) / bins:.0%}" for b in table["bucket"]]
    return table
