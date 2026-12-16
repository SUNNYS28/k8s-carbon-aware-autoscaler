"""
controller/main.py
===================
Custom Kubernetes autoscaler controller for the Cost/Carbon-Aware Autoscaler.

Purpose:
  Implements a reconciliation control loop that:
  1. Observes the target Deployment's current replica count and pod metrics.
  2. Queries the forecasting service for predicted workload.
  3. Queries the carbon/cost signal service for current signals.
  4. Evaluates the scaling policy (policy.py) to compute desired replicas.
  5. Patches the Deployment via Kubernetes API if replicas need to change.
  6. Emits structured JSON logs and Prometheus metrics for every decision.

Scope and limitations:
  - This is a STUDENT-SCALE reconciliation controller, not a production Kubernetes
    operator with CRDs, leader election, or full operator lifecycle management.
  - It manages a single named Deployment in a single namespace.
  - It uses the kubernetes Python client (in-cluster or kubeconfig-based).
  - It does NOT replace the HPA on a shared Deployment — use separate namespaces.

Key design choices:
  - In-cluster config with fallback to kubeconfig (for local development).
  - Prometheus metrics exposed on port 8080 (separate from main loop).
  - All signals are queried with timeouts; failures fall back gracefully.
  - Structured JSON logs make decisions machine-parseable for evaluation scripts.

RBAC needed (see k8s-manifests/rbac.yaml):
  - get/list/watch deployments in target namespace
  - patch/update deployments in target namespace
  - get pods in target namespace (for pod-level load estimation)
"""

import json
import logging
import math
import os
import sys
import time
import urllib.error
import urllib.request

from policy import PolicyConfig, PolicyInput, ScalingAction, evaluate
from prometheus_client import Counter, Gauge, Histogram, start_http_server


# ── Logging (structured JSON) ─────────────────────────────────────────────────
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if hasattr(record, "extra"):
            log.update(record.extra)
        if record.exc_info:
            log["exception"] = self.formatException(record.exc_info)
        return json.dumps(log)


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logging.basicConfig(handlers=[handler], level=logging.INFO)
logger = logging.getLogger("controller")

# ── Prometheus metrics ────────────────────────────────────────────────────────
DECISIONS = Counter(
    "controller_decisions_total",
    "Total scaling decisions made",
    ["action"],
)
CURRENT_REPLICAS = Gauge(
    "controller_current_replicas",
    "Current replica count of the managed deployment",
)
DESIRED_REPLICAS = Gauge(
    "controller_desired_replicas",
    "Desired replica count computed by the controller",
)
CARBON_INTENSITY = Gauge(
    "controller_carbon_intensity_gco2_kwh",
    "Carbon intensity at last reconciliation",
)
COST_SIGNAL = Gauge(
    "controller_cost_usd_per_replica_hour",
    "Simulated cost at last reconciliation (SIMULATED)",
)
FORECAST_VALUE = Gauge(
    "controller_forecast_load",
    "Forecasted load at last reconciliation",
)
CURRENT_LOAD = Gauge(
    "controller_current_load",
    "Current normalized load at last reconciliation",
)
RECONCILE_LATENCY = Histogram(
    "controller_reconcile_duration_seconds",
    "Time spent in each reconcile loop iteration",
)
LOOP_ERRORS = Counter(
    "controller_loop_errors_total",
    "Total reconcile loop errors",
    ["error_type"],
)

# ── Configuration ─────────────────────────────────────────────────────────────
TARGET_NAMESPACE = os.getenv("CONTROLLER_TARGET_NAMESPACE", "autoscaler")
TARGET_DEPLOYMENT = os.getenv("CONTROLLER_TARGET_DEPLOYMENT", "sample-workload")
LOOP_INTERVAL = int(os.getenv("CONTROLLER_LOOP_INTERVAL_SECONDS", "60"))
METRICS_PORT = int(os.getenv("CONTROLLER_METRICS_PORT", "8080"))
FORECASTING_SERVICE_URL = os.getenv("FORECASTING_SERVICE_URL", "http://forecasting-service:8001")
CARBON_COST_SERVICE_URL = os.getenv("CARBON_COST_SERVICE_URL", "http://carbon-cost-service:8002")
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://prometheus-operated.monitoring.svc.cluster.local:9090")
HTTP_TIMEOUT = int(os.getenv("CONTROLLER_HTTP_TIMEOUT_SECONDS", "5"))
REPLICA_CAPACITY_RPS = float(os.getenv("REPLICA_CAPACITY_RPS", "10"))

cfg = PolicyConfig(
    min_replicas=int(os.getenv("CONTROLLER_MIN_REPLICAS", "1")),
    max_replicas=int(os.getenv("CONTROLLER_MAX_REPLICAS", "10")),
    scale_up_threshold=float(os.getenv("CONTROLLER_SCALE_UP_THRESHOLD", "0.70")),
    scale_down_threshold=float(os.getenv("CONTROLLER_SCALE_DOWN_THRESHOLD", "0.30")),
    urgent_threshold=float(os.getenv("CONTROLLER_URGENT_THRESHOLD", "0.90")),
    cooldown_seconds=float(os.getenv("CONTROLLER_COOLDOWN_SECONDS", "120")),
    max_deferral_seconds=float(os.getenv("CONTROLLER_MAX_DEFERRAL_SECONDS", "300")),
    carbon_defer_threshold=float(os.getenv("CONTROLLER_CARBON_DEFER_THRESHOLD", "200")),
    cost_defer_threshold=float(os.getenv("CONTROLLER_COST_DEFER_THRESHOLD", "0.08")),
)


# ── State (in-process; reset on restart) ─────────────────────────────────────
class ControllerState:
    last_scale_time: float = 0.0
    last_deferral_time: float | None = None
    consecutive_errors: int = 0


state = ControllerState()


# ── Kubernetes client initialization ─────────────────────────────────────────
def init_kubernetes():
    """Initialize Kubernetes client; try in-cluster first, fallback to kubeconfig."""
    try:
        from kubernetes import client, config
        try:
            config.load_incluster_config()
            logger.info("Kubernetes: loaded in-cluster config")
        except Exception:
            config.load_kube_config()
            logger.info("Kubernetes: loaded kubeconfig (development mode)")
        return client.AppsV1Api(), client.CoreV1Api()
    except ImportError:
        logger.error("kubernetes Python package not installed")
        raise
    except Exception as exc:
        logger.error("Failed to initialize Kubernetes client: %s", exc)
        raise


# ── Helper: fetch current deployment info ────────────────────────────────────
def get_deployment_replicas(apps_v1, namespace: str, name: str) -> int | None:
    """Return the Deployment's desired replica count, or None on error.

    Ready replicas are observed separately by Kubernetes and can temporarily
    lag behind the desired count during scheduling and rollouts. Scaling
    decisions must use spec.replicas so an in-progress rollout does not cause
    the controller to mistake unavailable pods for a lower desired scale.
    """
    try:
        dep = apps_v1.read_namespaced_deployment(name=name, namespace=namespace)
        desired_replicas = dep.spec.replicas
        return desired_replicas if desired_replicas is not None else 1
    except Exception as exc:
        logger.warning("Failed to read deployment %s/%s: %s", namespace, name, exc)
        LOOP_ERRORS.labels(error_type="k8s_read").inc()
        return None


def patch_replicas(apps_v1, namespace: str, name: str, desired: int) -> bool:
    """Patch the deployment to the desired replica count. Returns True on success."""
    try:
        body = {"spec": {"replicas": desired}}
        apps_v1.patch_namespaced_deployment_scale(
            name=name,
            namespace=namespace,
            body=body,
        )
        logger.info(
            "Patched deployment %s/%s → %d replicas",
            namespace, name, desired,
        )
        return True
    except Exception as exc:
        logger.error("Failed to patch deployment %s/%s: %s", namespace, name, exc)
        LOOP_ERRORS.labels(error_type="k8s_patch").inc()
        return False


# ── Helper: query current load from Prometheus ───────────────────────────────
def get_current_load(current_replicas: int) -> float | None:
    """
    Query Prometheus for recent CPU utilization or request rate.
    Returns normalized load fraction (0.0 = idle, 1.0 = at capacity, >1.0 = overloaded).
    Returns None when neither metric is available; callers must not treat
    missing telemetry as a measured load value.
    """
    # Try CPU utilization first (requires metrics-server / kube-state-metrics)
    query = (
        f'sum(rate(container_cpu_usage_seconds_total{{namespace="{TARGET_NAMESPACE}",'
        f'pod=~"sample-workload.*",container!="POD"}}[2m])) '
        f'/ sum(kube_pod_container_resource_requests{{namespace="{TARGET_NAMESPACE}",'
        f'resource="cpu",container="sample-workload"}})'
    )
    try:
        import urllib.parse
        params = urllib.parse.urlencode({"query": query})
        url = f"{PROMETHEUS_URL}/api/v1/query?{params}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read())
        results = data.get("data", {}).get("result", [])
        if results:
            val = float(results[0]["value"][1])
            if math.isfinite(val) and val >= 0:
                return val
    except Exception:
        pass

    # Fallback: request rate normalized to per-replica capacity
    req_query = f'sum(rate(http_requests_total{{namespace="{TARGET_NAMESPACE}"}}[2m]))'
    try:
        import urllib.parse
        params = urllib.parse.urlencode({"query": req_query})
        url = f"{PROMETHEUS_URL}/api/v1/query?{params}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read())
        results = data.get("data", {}).get("result", [])
        if results:
            total_rps = float(results[0]["value"][1])
            # Normalize req/s to capacity fraction using REPLICA_CAPACITY_RPS
            val = total_rps / (max(1, current_replicas) * REPLICA_CAPACITY_RPS)
            if math.isfinite(val) and val >= 0:
                return val
    except Exception:
        pass

    logger.warning("Could not fetch load from Prometheus; load telemetry is unavailable")
    LOOP_ERRORS.labels(error_type="prometheus_load_unavailable").inc()
    return None


# ── Helper: query forecasting service ────────────────────────────────────────
def parse_forecast_response(
    data: dict,
    current_replicas: int,
    replica_capacity_rps: float = REPLICA_CAPACITY_RPS,
) -> tuple[float | None, str, str | None]:
    """
    Parse and normalize /predict response into a 0.0-1.0+ capacity fraction.
    Ignores synthetic_fallback predictions so the controller falls back cleanly
    to observed current_load when Prometheus history is unavailable.
    """
    data_source = data.get("data_source", "unknown")
    method = data.get("method", "unknown")
    warning = data.get("warning")

    if data_source == "synthetic_fallback":
        logger.warning(
            "Forecasting service used synthetic_fallback; falling back to current load only"
        )
        return None, "synthetic_fallback_ignored", warning

    predicted_rps = float(data["predicted_value"])
    capacity = max(1, current_replicas) * max(0.1, replica_capacity_rps)
    normalized = max(0.0, predicted_rps / capacity)
    if not math.isfinite(normalized):
        return None, "invalid_forecast", "Non-finite forecast value"
    return normalized, method, warning


def get_forecast(current_replicas: int) -> tuple[float | None, str, str | None]:
    """
    Query the forecasting service for predicted load (normalized capacity fraction).
    Returns (predicted_load, method, warning) or (None, "unavailable", error_msg).
    """
    url = f"{FORECASTING_SERVICE_URL}/predict"
    try:
        payload = json.dumps({"observations": [], "horizon_steps": 1}).encode()
        req = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read())
        return parse_forecast_response(data, current_replicas, REPLICA_CAPACITY_RPS)
    except Exception as exc:
        logger.warning("Forecasting service unavailable: %s", exc)
        LOOP_ERRORS.labels(error_type="forecast_fetch").inc()
        return None, "unavailable", str(exc)


# ── Helper: query carbon/cost signals ────────────────────────────────────────
def get_signals() -> tuple[float | None, float | None, str, str]:
    """
    Query the carbon/cost service for current signals.
    Returns (carbon_gco2_kwh, cost_usd_hr, carbon_source, cost_source)
    or (None, None, ...) on failure.
    """
    url = f"{CARBON_COST_SERVICE_URL}/signals"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read())
        carbon = float(data["carbon"]["value_gco2_kwh"])
        cost = float(data["cost"]["value_usd_per_replica_hour"])
        carbon_src = data["carbon"].get("source", "unknown")
        cost_src = data["cost"].get("source", "simulated_curve")
        return carbon, cost, carbon_src, cost_src
    except Exception as exc:
        logger.warning("Carbon/cost service unavailable: %s", exc)
        LOOP_ERRORS.labels(error_type="signal_fetch").inc()
        return None, None, "unavailable", "unavailable"


# ── Main reconcile loop ───────────────────────────────────────────────────────
def reconcile(apps_v1) -> None:
    """
    One reconciliation iteration.
    Observe → Forecast → Signals → Decide → Act → Log → Metrics
    """
    with RECONCILE_LATENCY.time():
        # 1. Observe
        current_replicas = get_deployment_replicas(apps_v1, TARGET_NAMESPACE, TARGET_DEPLOYMENT)
        if current_replicas is None:
            logger.error("Cannot read deployment; skipping reconcile")
            return

        current_load = get_current_load(current_replicas)
        if current_load is None:
            # Fail closed: do not scale from fabricated load data. A later
            # reconciliation can retry when Prometheus telemetry recovers.
            logger.error(
                "Current load telemetry unavailable; preserving %d replicas and skipping reconcile",
                current_replicas,
            )
            CURRENT_REPLICAS.set(current_replicas)
            return

        # 2. Forecast
        forecast_load, forecast_method, forecast_warning = get_forecast(current_replicas)

        # 3. Signals
        carbon, cost, carbon_src, cost_src = get_signals()

        # 4. Decide
        inp = PolicyInput(
            current_replicas=current_replicas,
            current_load=current_load,
            forecast_load=forecast_load,
            carbon_gco2_kwh=carbon,
            cost_usd_per_hr=cost,
            last_scale_time=state.last_scale_time,
            last_deferral_time=state.last_deferral_time,
            carbon_source=carbon_src,
            cost_source=cost_src,
            forecast_method=forecast_method,
            forecast_warning=forecast_warning,
        )
        decision = evaluate(inp, cfg)

        # 5. Update deferral state
        if decision.action == ScalingAction.DEFER:
            if state.last_deferral_time is None:
                state.last_deferral_time = time.time()
        else:
            state.last_deferral_time = None

        # 6. Act
        patched = False
        if decision.desired_replicas != current_replicas and decision.action not in (
            ScalingAction.NO_CHANGE,
            ScalingAction.COOLDOWN,
            ScalingAction.DEFER,
        ):
            patched = patch_replicas(
                apps_v1, TARGET_NAMESPACE, TARGET_DEPLOYMENT, decision.desired_replicas
            )
            if patched:
                state.last_scale_time = time.time()

        # 7. Structured log
        log_record = {
            "event": "scaling_decision",
            "action": decision.action.value,
            "current_replicas": current_replicas,
            "desired_replicas": decision.desired_replicas,
            "current_load": round(current_load, 4),
            "forecast_load": round(forecast_load, 4) if forecast_load is not None else None,
            "carbon_gco2_kwh": round(carbon, 1) if carbon is not None else None,
            "cost_usd_per_hr_simulated": round(cost, 5) if cost is not None else None,
            "carbon_source": carbon_src,
            "cost_source": cost_src,
            "forecast_method": forecast_method,
            "patched": patched,
            "reason": decision.reason,
        }
        logger.info("Reconcile complete", extra={"extra": log_record})

        # 8. Prometheus metrics
        DECISIONS.labels(action=decision.action.value).inc()
        CURRENT_REPLICAS.set(current_replicas)
        DESIRED_REPLICAS.set(decision.desired_replicas)
        CURRENT_LOAD.set(current_load)
        if forecast_load is not None:
            FORECAST_VALUE.set(forecast_load)
        if carbon is not None:
            CARBON_INTENSITY.set(carbon)
        if cost is not None:
            COST_SIGNAL.set(cost)


def run_loop(apps_v1) -> None:
    """Main reconciliation loop. Runs indefinitely."""
    logger.info(
        "Controller starting",
        extra={"extra": {
            "namespace": TARGET_NAMESPACE,
            "deployment": TARGET_DEPLOYMENT,
            "loop_interval_s": LOOP_INTERVAL,
            "config": {
                "min_replicas": cfg.min_replicas,
                "max_replicas": cfg.max_replicas,
                "scale_up_threshold": cfg.scale_up_threshold,
                "cooldown_seconds": cfg.cooldown_seconds,
                "max_deferral_seconds": cfg.max_deferral_seconds,
            },
        }},
    )
    while True:
        try:
            reconcile(apps_v1)
            state.consecutive_errors = 0
        except KeyboardInterrupt:
            logger.info("Controller stopped by user")
            break
        except Exception as exc:  # noqa: BLE001
            state.consecutive_errors += 1
            logger.error(
                "Reconcile loop error #%d: %s",
                state.consecutive_errors,
                exc,
                exc_info=True,
            )
            LOOP_ERRORS.labels(error_type="reconcile_unhandled").inc()
            # Back-off on repeated errors
            backoff = min(LOOP_INTERVAL * state.consecutive_errors, 300)
            logger.info("Backing off %ds before next reconcile", backoff)
            time.sleep(backoff)
            continue

        time.sleep(LOOP_INTERVAL)


def main() -> None:
    # Start Prometheus metrics server in background thread
    logger.info("Starting metrics server on port %d", METRICS_PORT)
    start_http_server(METRICS_PORT)

    apps_v1, _ = init_kubernetes()
    run_loop(apps_v1)


if __name__ == "__main__":
    main()
