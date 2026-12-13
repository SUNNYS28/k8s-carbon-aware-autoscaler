"""
tests/test_forecaster.py
=========================
Unit tests for the forecasting service core logic.
Covers: SES forecast, mean fallback, zero fallback, accuracy metrics,
        edge cases (empty, single value, constant series).
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'forecasting-service'))

import pytest
from forecaster import MIN_HISTORY_POINTS, compute_accuracy, forecast


# ── Basic functionality ───────────────────────────────────────────────────────
class TestForecastBasic:
    def test_empty_observations_returns_zero_fallback(self):
        result = forecast([])
        assert result.predicted_value == 0.0
        assert result.method == "zero_fallback"
        assert result.warning is not None

    def test_single_value_returns_mean_fallback(self):
        result = forecast([42.0])
        assert result.method == "mean_fallback"
        assert result.predicted_value == pytest.approx(42.0, abs=0.01)
        assert result.warning is not None

    def test_insufficient_history_returns_mean(self):
        obs = [10.0, 11.0, 9.0]  # fewer than MIN_HISTORY_POINTS
        result = forecast(obs)
        assert result.method == "mean_fallback"
        expected_mean = sum(obs) / len(obs)
        assert result.predicted_value == pytest.approx(expected_mean, abs=0.01)

    def test_sufficient_history_uses_ses(self):
        obs = [10.0, 12.0, 11.0, 13.0, 12.0, 14.0, 13.0, 15.0]
        result = forecast(obs)
        # SES should be used when statsmodels is available
        assert result.method in ("ses", "mean_fallback")  # mean_fallback if no statsmodels
        assert result.predicted_value >= 0.0
        assert math.isfinite(result.predicted_value)

    def test_predicted_value_always_non_negative(self):
        """Forecast should never return negative values."""
        for obs in [[], [0.0], [1.0] * 10, [100.0, 50.0, 1.0, 0.5, 0.1]]:
            result = forecast(obs)
            assert result.predicted_value >= 0.0, f"Got {result.predicted_value} for {obs}"

    def test_bounds_are_ordered(self):
        """Lower bound <= predicted <= upper bound."""
        obs = list(range(1, 20, 2))  # [1, 3, 5, ..., 19]
        result = forecast(obs)
        assert result.lower_bound <= result.predicted_value
        assert result.predicted_value <= result.upper_bound

    def test_constant_series_does_not_crash(self):
        """All-same values should not raise an exception."""
        obs = [50.0] * 15
        result = forecast(obs)
        assert result.predicted_value >= 0.0
        assert math.isfinite(result.predicted_value)

    def test_data_points_used_matches_input(self):
        obs = [float(i) for i in range(10)]
        result = forecast(obs)
        assert result.data_points_used == 10


# ── Horizon steps ─────────────────────────────────────────────────────────────
class TestHorizonSteps:
    def test_horizon_1(self):
        obs = [float(i) for i in range(1, 20)]
        r = forecast(obs, horizon_steps=1)
        assert r.predicted_value >= 0.0

    def test_horizon_5_larger_ci(self):
        """Larger horizon should produce wider confidence interval (more uncertainty)."""
        obs = [float(i) for i in range(1, 20)]
        r1 = forecast(obs, horizon_steps=1)
        r5 = forecast(obs, horizon_steps=5)
        # CI width at horizon 5 should be >= CI width at horizon 1
        ci1 = r1.upper_bound - r1.lower_bound
        ci5 = r5.upper_bound - r5.lower_bound
        assert ci5 >= ci1 - 0.01  # allow tiny floating-point slack


# ── Evaluation mode ───────────────────────────────────────────────────────────
class TestEvaluation:
    def test_evaluate_returns_mae_rmse(self):
        obs = [float(i) for i in range(1, 50)]
        result = forecast(obs, evaluate=True)
        if result.method == "ses":  # only check when SES is used
            assert result.mae is not None
            assert result.rmse is not None
            assert result.mae >= 0.0
            assert result.rmse >= result.mae - 0.001  # RMSE >= MAE

    def test_evaluate_false_no_metrics(self):
        obs = [float(i) for i in range(1, 20)]
        result = forecast(obs, evaluate=False)
        assert result.mae is None
        assert result.rmse is None


# ── compute_accuracy function ─────────────────────────────────────────────────
class TestComputeAccuracy:
    def test_perfect_predictions_zero_error(self):
        actuals = [1.0, 2.0, 3.0, 4.0, 5.0]
        preds = [1.0, 2.0, 3.0, 4.0, 5.0]
        acc = compute_accuracy(actuals, preds)
        assert acc["mae"] == pytest.approx(0.0, abs=1e-9)
        assert acc["rmse"] == pytest.approx(0.0, abs=1e-9)

    def test_constant_error(self):
        """If all errors are 1.0, MAE == RMSE == 1.0."""
        actuals = [1.0, 2.0, 3.0]
        preds = [2.0, 3.0, 4.0]
        acc = compute_accuracy(actuals, preds)
        assert acc["mae"] == pytest.approx(1.0, abs=1e-9)
        assert acc["rmse"] == pytest.approx(1.0, abs=1e-9)

    def test_rmse_penalizes_large_errors_more(self):
        """RMSE is larger than MAE when error is uneven."""
        actuals = [0.0, 0.0, 0.0]
        preds = [0.0, 0.0, 3.0]  # one large error
        acc = compute_accuracy(actuals, preds)
        assert acc["rmse"] > acc["mae"]

    def test_mismatched_length_raises(self):
        with pytest.raises(ValueError):
            compute_accuracy([1.0, 2.0], [1.0])

    def test_empty_raises(self):
        with pytest.raises(ValueError):
            compute_accuracy([], [])

    def test_n_field(self):
        actuals = [1.0, 2.0, 3.0]
        preds = [1.0, 2.0, 3.0]
        acc = compute_accuracy(actuals, preds)
        assert acc["n"] == 3.0


# ── MIN_HISTORY_POINTS constant ───────────────────────────────────────────────
class TestMinHistoryPoints:
    def test_exactly_at_boundary_uses_mean_or_ses(self):
        # At exactly MIN_HISTORY_POINTS, either method is valid
        obs = [10.0] * MIN_HISTORY_POINTS
        result = forecast(obs)
        assert result.method in ("ses", "mean_fallback")
        assert result.predicted_value >= 0.0

    def test_one_below_boundary_uses_mean(self):
        obs = [10.0] * (MIN_HISTORY_POINTS - 1)
        result = forecast(obs)
        assert result.method == "mean_fallback"
