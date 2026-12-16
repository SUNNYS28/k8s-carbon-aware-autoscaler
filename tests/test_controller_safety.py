"""Regression tests for controller observations and telemetry failure handling."""

import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "controller"))

import main as controller_main  # noqa: E402


def test_get_deployment_replicas_uses_spec_replicas_during_rollout():
    apps_v1 = SimpleNamespace(
        read_namespaced_deployment=lambda **_: SimpleNamespace(
            spec=SimpleNamespace(replicas=4),
            status=SimpleNamespace(ready_replicas=2),
        )
    )

    assert controller_main.get_deployment_replicas(apps_v1, "autoscaler", "sample-workload") == 4


def test_get_deployment_replicas_defaults_only_when_spec_is_unset():
    apps_v1 = SimpleNamespace(
        read_namespaced_deployment=lambda **_: SimpleNamespace(
            spec=SimpleNamespace(replicas=None),
            status=SimpleNamespace(ready_replicas=0),
        )
    )

    assert controller_main.get_deployment_replicas(apps_v1, "autoscaler", "sample-workload") == 1


def test_get_current_load_returns_none_when_both_prometheus_queries_have_no_data(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"data": {"result": []}}'

    monkeypatch.setattr(controller_main.urllib.request, "urlopen", lambda *_, **__: FakeResponse())

    assert controller_main.get_current_load(current_replicas=2) is None


def test_reconcile_skips_scaling_when_load_telemetry_is_unavailable(monkeypatch):
    monkeypatch.setattr(controller_main, "get_deployment_replicas", lambda *args: 3)
    monkeypatch.setattr(controller_main, "get_current_load", lambda *_: None)
    monkeypatch.setattr(
        controller_main,
        "get_forecast",
        lambda *_: pytest.fail("forecast must not be used after current telemetry failure"),
    )
    monkeypatch.setattr(
        controller_main,
        "patch_replicas",
        lambda *args: pytest.fail("controller must not patch replicas without load telemetry"),
    )

    controller_main.reconcile(apps_v1=object())
