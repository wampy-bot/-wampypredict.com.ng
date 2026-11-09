import numpy as np
import pandas as pd
import pytest

from fpred.evaluate.report import build_report, write_report


def predictions() -> pd.DataFrame:
    return pd.DataFrame({
        "match_id": [1, 2, 3, 4],
        "home_goals": [2, 0, 1, 3], "away_goals": [1, 0, 1, 0],
        "home": [0.5, 0.4, 0.3, 0.6], "draw": [0.3, 0.3, 0.4, 0.2], "away": [0.2, 0.3, 0.3, 0.2],
        "over_1.5": [0.7, 0.6, 0.6, 0.7], "over_2.5": [0.5, 0.4, 0.4, 0.5],
        "btts_yes": [0.5, 0.4, 0.5, 0.4],
        "home_over_0.5": [0.8, 0.7, 0.7, 0.8], "away_over_0.5": [0.6, 0.6, 0.6, 0.5],
    })


def odds() -> pd.DataFrame:  # 1X2 odds for matches 1 and 2 only
    return pd.DataFrame({"match_id": [1, 1, 1, 2, 2, 2], "market": ["1X2"] * 6,
                         "selection": ["H", "D", "A"] * 2,
                         "price": [2.0, 3.4, 4.0, 2.5, 3.2, 3.0]})


def test_bookmaker_is_scored_only_where_odds_exist() -> None:
    s = build_report(predictions(), odds()).summary.set_index("market")
    assert s.loc["1X2", "matches"] == 4 and s.loc["1X2", "book_matches"] == 2
    assert s.loc["over_2.5", "book_matches"] == 0 and np.isnan(s.loc["over_2.5", "book_log_loss"])
    # the model on the same two matches: a home win (2-1) and a draw (0-0)
    assert s.loc["1X2", "book_log_loss_model"] == pytest.approx(-(np.log(0.5) + np.log(0.3)) / 2)
    assert "HT 1X2" not in s.index      # no half-time scores, so no half markets


def test_baseline_is_always_guessing_the_average() -> None:
    s = build_report(predictions(), odds()).summary.set_index("market")
    # over 2.5 happened in 2 of 4 matches; results were H, D, D, H
    assert s.loc["over_2.5", "base_log_loss"] == pytest.approx(np.log(2))
    assert s.loc["1X2", "base_log_loss"] == pytest.approx(np.log(2))


def test_write_report(tmp_path) -> None:
    path = tmp_path / "r.md"
    write_report(build_report(predictions(), odds()), path)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Replay report") and "| 1X2 |" in text
