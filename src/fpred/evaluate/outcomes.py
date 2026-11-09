"""What actually happened, for every yes/no market the model predicts."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd


def half_time_goals(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    return df["ht_home_goals"].astype(float), df["ht_away_goals"].astype(float)


def _ht_total(d: pd.DataFrame) -> pd.Series:
    home, away = half_time_goals(d)
    return home + away


# market -> (needs the half-time score, did it happen?)
_RULES: dict[str, tuple[bool, Callable[[pd.DataFrame], pd.Series]]] = {
    "over_1.5": (False, lambda d: d.home_goals + d.away_goals >= 2),
    "over_2.5": (False, lambda d: d.home_goals + d.away_goals >= 3),
    "btts_yes": (False, lambda d: (d.home_goals > 0) & (d.away_goals > 0)),
    "home_over_0.5": (False, lambda d: d.home_goals > 0),
    "away_over_0.5": (False, lambda d: d.away_goals > 0),
    "h1_over_1.5": (True, lambda d: _ht_total(d) >= 2),
    "either_half_over_2.5": (True, lambda d: (_ht_total(d) >= 3)
                             | (d.home_goals + d.away_goals - _ht_total(d) >= 3)),
    "home_any_half_over_2.5": (True, lambda d: (half_time_goals(d)[0] >= 3)
                               | (d.home_goals - half_time_goals(d)[0] >= 3)),
    "away_any_half_over_2.5": (True, lambda d: (half_time_goals(d)[1] >= 3)
                               | (d.away_goals - half_time_goals(d)[1] >= 3)),
}
BINARY_MARKETS: tuple[str, ...] = tuple(_RULES)


def usable_rows(predictions: pd.DataFrame, market: str) -> pd.DataFrame:
    """Rows on which ``market`` can be scored (half markets need a half-time score)."""
    if market not in predictions.columns:
        return predictions.iloc[0:0]
    needs_ht, _ = _RULES[market]
    if not needs_ht:
        return predictions
    if not {"ht_home_goals", "ht_away_goals"} <= set(predictions.columns):
        return predictions.iloc[0:0]
    return predictions[predictions[["ht_home_goals", "ht_away_goals"]].notna().all(axis=1)]


def outcome(rows: pd.DataFrame, market: str) -> np.ndarray:
    """1 where ``market`` happened, 0 where it didn't."""
    return _RULES[market][1](rows).to_numpy(dtype=int)
