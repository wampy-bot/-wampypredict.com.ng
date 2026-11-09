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


def test_broken_probabilities_are_counted_not_hidden() -> None:
    df = predictions()
    df.loc[0, "over_2.5"] = np.nan
    report = build_report(df, odds())
    s = report.summary.set_index("market")
    assert s.loc["over_2.5", "invalid"] == 1 and s.loc["over_2.5", "matches"] == 3
    assert s.loc["1X2", "invalid"] == 0
    assert all(not b.startswith("-") for b in report.calibration["over_2.5"].bucket)


def _binary_frame(p: np.ndarray, hits: np.ndarray) -> pd.DataFrame:
    n = len(p)
    return pd.DataFrame({"match_id": range(n), "home_goals": np.where(hits, 3, 0),
                         "away_goals": [0] * n, "over_2.5": p})


def test_a_clear_edge_is_tested() -> None:
    rng = np.random.default_rng(5)
    hits = rng.random(400) < 0.5
    row = build_report(_binary_frame(np.where(hits, 0.8, 0.2), hits),
                       odds()).summary.set_index("market").loc["over_2.5"]
    assert row.verdict == "tested: beats guessing"
    assert row.edge < 0 and row.edge + 2 * row.edge_se < 0


def test_a_tiny_noisy_edge_is_not_reliable_yet() -> None:
    rng = np.random.default_rng(6)
    hits = rng.random(400) < 0.5
    p = np.clip(0.5 + 0.02 * (hits - 0.5) + rng.normal(0, 0.1, 400), 0.05, 0.95)
    row = build_report(_binary_frame(p, hits), odds()).summary.set_index("market").loc["over_2.5"]
    assert row.verdict == "not reliable yet"


def test_little_data_predictions_are_counted() -> None:
    df = predictions()
    df["home_known"], df["away_known"] = [True, False, True, True], [True, True, True, True]
    assert build_report(df, odds()).little_data == 1


def test_write_report(tmp_path) -> None:
    path = tmp_path / "r.md"
    write_report(build_report(predictions(), odds()), path)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Replay report") and "| 1X2 |" in text


def test_write_tuning_report(tmp_path) -> None:
    from fpred.evaluate.report import write_tuning_report
    from fpred.evaluate.tuning import GoalsSettings, TuningResult
    from fpred.models.calibration import IDENTITY
    report = build_report(predictions(), odds())
    settings = GoalsSettings("E0", 1.0, {"over_2.5": IDENTITY}, {"1X2": "not reliable yet"},
                             ["2020-21"], ["2023-24"], "2026-11-09T00:00:00Z", {})
    result = TuningResult(settings, {0.5: 1.0, 1.0: 0.9}, report, report)
    path = tmp_path / "t.md"
    write_tuning_report(result, path)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Tuning report") and "| 1.0 |" in text
