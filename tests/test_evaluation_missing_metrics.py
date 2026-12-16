"""Regression tests ensuring missing Prometheus metrics stay missing."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import evaluate  # noqa: E402


def test_missing_replica_metric_does_not_create_synthetic_pod_hours(monkeypatch):
    def fake_query(promql, url=evaluate.PROMETHEUS_URL, eval_time=None):
        if "http_requests_total" in promql:
            return 12.0
        if "http_request_duration_seconds_bucket" in promql:
            return 0.25
        if "http_errors_total" in promql:
            return 0.0
        if "kube_deployment_spec_replicas" in promql:
            return None
        return None

    monkeypatch.setattr(evaluate, "query_prometheus", fake_query)

    metrics = evaluate.gather_namespace_metrics(
        "autoscaler", "http://prometheus.invalid", duration_hours=0.5
    )

    assert metrics["avg_replicas"] is None
    assert metrics["pod_hours"] is None
    assert metrics["estimated_carbon_gco2_synthetic"] is None
    assert metrics["estimated_cost_usd_simulated"] is None
    assert metrics["data_source"] == "PROMETHEUS_PARTIAL"
    assert "Unavailable" in metrics["carbon_calculation"]
    assert "Unavailable" in metrics["cost_calculation"]
