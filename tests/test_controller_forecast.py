"""
tests/test_controller_forecast.py
===================================
Unit tests for controller forecast response parsing and normalization.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "controller"))

from main import parse_forecast_response  # noqa: E402


class TestForecastResponseParsing:
    def test_prometheus_forecast_is_normalized_by_capacity(self):
        data = {
            "predicted_value": 14.0,
            "method": "ses",
            "data_source": "prometheus",
            "warning": None,
        }
        load, method, warning = parse_forecast_response(
            data, current_replicas=2, replica_capacity_rps=10.0
        )
        assert load == pytest.approx(0.70, abs=1e-6)
        assert method == "ses"
        assert warning is None

    def test_synthetic_fallback_is_ignored(self):
        data = {
            "predicted_value": 32.5,
            "method": "ses",
            "data_source": "synthetic_fallback",
            "warning": "Prometheus unreachable",
        }
        load, method, warning = parse_forecast_response(
            data, current_replicas=1, replica_capacity_rps=10.0
        )
        assert load is None
        assert method == "synthetic_fallback_ignored"
        assert warning == "Prometheus unreachable"

    def test_negative_prediction_clamped_to_zero(self):
        data = {
            "predicted_value": -3.0,
            "method": "ses",
            "data_source": "prometheus",
        }
        load, _, _ = parse_forecast_response(
            data, current_replicas=1, replica_capacity_rps=10.0
        )
        assert load == 0.0

