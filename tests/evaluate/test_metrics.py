import numpy as np
import pytest

from fpred.evaluate.metrics import brier, calibration_table, implied_probabilities, log_loss


def test_implied_probabilities_remove_the_margin() -> None:
    p = implied_probabilities([2.0, 3.5, 4.0])
    raw = [0.5, 1 / 3.5, 0.25]
    assert p == pytest.approx([r / sum(raw) for r in raw]) and sum(p) == pytest.approx(1)


def test_log_loss_and_brier() -> None:
    probs = np.array([[0.5, 0.3, 0.2], [0.2, 0.2, 0.6]])
    outcomes = np.array([0, 2])
    assert log_loss(probs, outcomes) == pytest.approx(-(np.log(0.5) + np.log(0.6)) / 2)
    assert brier(probs, outcomes) == pytest.approx(((0.25 + 0.09 + 0.04) + (0.04 + 0.04 + 0.16)) / 2)
    assert log_loss(np.array([[1.0, 0.0]]), np.array([1])) == pytest.approx(-np.log(1e-12))


def test_calibration_table_buckets() -> None:
    t = calibration_table(np.array([0.05, 0.08, 0.62, 0.68]), np.array([0, 1, 1, 1]))
    assert t.matches.tolist() == [2, 2]
    assert t.observed.tolist() == pytest.approx([0.5, 1.0])
    assert t.predicted.tolist() == pytest.approx([0.065, 0.65])
