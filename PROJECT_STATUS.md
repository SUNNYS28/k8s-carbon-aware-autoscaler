# PROJECT_STATUS.md — Cost/Carbon-Aware Kubernetes Autoscaler

**Last updated**: 2026-12-13  
**Current model**: Gemini 4 Hydrogen (continued from Claude Sonnet 4.6 checkpoint `94a8ecd`)

---

## Current Status: COMPLETE & VERIFIED (Local k3d Cluster + Live Prometheus Evaluation)

---

## Component Status

| Component | Classification | Notes |
|---|---|---|
| Sample workload (`sample-workload/`) | **Complete and verified** | FastAPI service (`v2`) running `linux/arm64` in `autoscaler` and `autoscaler-baseline`; `/health`, `/ready`, `/metrics`, `/stress` verified. |
| Forecasting service (`forecasting-service/`) | **Complete and verified** | `statsmodels==0.14.4` + `pandas<3.0` fixed; `SimpleExpSmoothing` (`statsmodels_available=true`) querying live Prometheus `sum(rate(http_requests_total{namespace="autoscaler"}[1m]))`. |
| Carbon & cost service (`carbon-cost-service/`) | **Complete and verified** | `/signals`, `/carbon`, `/cost`, `/carbon/profile`, `/cost/profile` running in `autoscaler`; deterministic fixture (`FIXTURE`) + simulated curve (`SIMULATED`). |
| Custom controller (`controller/`) | **Complete and verified** | `carbon-controller` reconciling every 60s with normalized forecast parsing, RBAC least privilege, JSON logs, and `:8080/metrics`. |
| Baseline HPA (`k8s-manifests/hpa-baseline.yaml`) | **Complete and verified** | `sample-workload-hpa` active in `autoscaler-baseline` (`cpu: <val>%/70%`, `min=1`, `max=5`); scaled `1 → 5` during `spike-load.js`. |
| Prometheus & ServiceMonitors | **Complete and verified** | All 5 `ServiceMonitor` targets (`sample-workload` ×2, `forecasting-service`, `carbon-cost-service`, `carbon-controller-metrics`) confirmed `up`. |
| Grafana Dashboard | **Complete and verified** | ConfigMap `autoscaler-dashboard` (`grafana_dashboard=1`) in `monitoring`; dashboard `carbon-autoscaler-v1` (14 panels) confirmed loaded via Grafana API. |
| Unit tests (`tests/`) | **Complete and verified** | 63/63 passing (`python -m pytest tests/ -v`), including `test_controller_forecast.py`. |
| Linting (`ruff`) | **Complete and verified** | `ruff check .` exits 0 with 0 errors. |
| Load tests & Evaluation | **Complete and verified** | Sequential in-cluster `k6` `spike-load.js` on both namespaces + live Prometheus `evaluate.py` + live moderate-load `DEFER` check. |
| Documentation | **Complete and verified** | `README.md`, `PROJECT_PLAN.md`, `PROJECT_STATUS.md`, `HANDOVER_REPORT.md`, `docs/*.md`, `docs/adr/`, `docs/images/`. |

---

## Verified Cluster & Evaluation Results (2026-12-13)

### 1. Sequential `spike-load.js` Comparison (7-minute identical stages, in-cluster `grafana/k6`)

| Metric | Custom Controller (`autoscaler`) | HPA Baseline (`autoscaler-baseline`) | Diff | Source |
|---|---:|---:|---:|---|
| Avg Request Rate (Prometheus) | `13.027 req/s` | `8.006 req/s` | `+62.7%` | **MEASURED** |
| p95 Latency (Prometheus) | `2.2930 s` | `2.3318 s` | `-1.7%` | **MEASURED** |
| k6 Client Throughput | `12.47 req/s` (5,241 reqs) | `9.01 req/s` (3,786 reqs) | `+38.4%` | **MEASURED** |
| k6 Client p95 Latency | `2.41 s` (max `3.14 s`) | `4.95 s` (max `11.87 s`) | `-51.3%` | **MEASURED** |
| k6 Failed Requests | `0.00%` (0/5,241) | `0.18%` (7/3,786) | — | **MEASURED** |
| Workload Pod Restarts | `0` | `2` per Pod | — | **MEASURED** |
| Avg Replicas (Prometheus) | `4.57` | `4.14` | `+10.4%` | **MEASURED** |
| Pod-Hours | `0.5484` | `0.4968` | `+10.4%` | **ESTIMATED** |
| Estimated Carbon [SYNTHETIC] | `1.65 gCO2` | `1.49 gCO2` | `+10.7%` | **SYNTHETIC** |
| Estimated Cost [SIMULATED] | `$0.0274` | `$0.0248` | `+10.4%` | **SIMULATED** |

- **Why replicas were higher during the spike**: Carbon (`468–471 gCO2/kWh`) and simulated cost (`$0.072/hr`) were both elevated, AND load exceeded `urgent_threshold` (`0.90`). Following the **safety-first policy**, `carbon-controller` immediately issued `URGENT_SCALE_UP` (`1 → 4 → 5` replicas), overriding both cooldown and deferral, preventing Pod restarts and request failures while serving `+62.7%` more server-side RPS than HPA.

### 2. Live Non-Urgent Deferral Verification (`08:37–08:40 UTC`)
Under moderate load (`72.9%` and `79.3%` normalized CPU, above `0.70` scale-up threshold and below `0.90` urgent threshold) with `carbon = 466.7–467.7 gCO2/kWh (> 200)` and `cost = $0.0727–$0.0729/hr (> $0.06)`:
- `carbon-controller` logged `action: "defer"`, `patched: false` (verified directly in pod logs).

### 3. Forecasting Service Accuracy
- Live Prometheus 30-sample window (`0.222–22.539 req/s`): `method = ses`, `MAE = 9.2654`, `RMSE = 9.5159` (holdout across post-spike drop).
- Synthetic sinusoidal `/accuracy` benchmark: `method = ses`, `mae_rolling = 4.2694`, `rmse_rolling = 5.2179`.

---

## Bugs Fixed During Continuation

1. `scripts/build-and-deploy.sh`: Replaced hardcoded `--platform linux/amd64` with host architecture detection (`linux/arm64` on Apple Silicon), resolving `ErrImageNeverPull` on all 4 services, and added Grafana dashboard ConfigMap provisioning.
2. `scripts/setup-cluster.sh`: Removed stray leading backtick on line 2.
3. `forecasting-service/requirements.txt`: Pinned `pandas>=2.2.0,<3.0.0` to fix `statsmodels==0.14.4` `deprecate_kwarg()` `TypeError` crash-loop.
4. `forecasting-service/serve.py` & `k8s-manifests/services-deployment.yaml`: Updated `PROMETHEUS_METRIC_QUERY` to `sum(rate(http_requests_total{namespace="autoscaler"}[1m]))`.
5. `controller/main.py`: Added `parse_forecast_response()` to normalize predicted RPS by `current_replicas * REPLICA_CAPACITY_RPS` and ignore `synthetic_fallback` responses.
6. `k8s-manifests/controller-deployment.yaml` & `.env.example`: Adjusted `CONTROLLER_COST_DEFER_THRESHOLD` from `0.08` to `0.06` so peak hours (`$0.06–$0.08/hr`) trigger deferral with strict `>`.
7. `scripts/evaluate.py`: Fixed `DRY_RUN` print message during live runs, added `--baseline-end-time` / `--custom-end-time` window alignment, safe zero error rate reporting, and controller decision aggregation.

---

## Remaining Limitations / Optional Manual Steps

- **Real grid carbon data**: Currently using the deterministic 24-hour fixture (`FIXTURE`). To use live grid data, obtain a free ElectricityMaps API key and inject `ELECTRICITY_MAPS_API_KEY` via a Kubernetes Secret.
- **Simulated cost**: Cost values are computed from a synthetic sinusoidal curve (`SIMULATED`).
- **Grafana UI**: Port-forward `svc/monitoring-grafana` and log in as `admin` (retrieve password via `kubectl get secret -n monitoring monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d`).
- **Next task (if continuing later)**: None required for project completion; optionally run `load-tests/daily-cycle.js` against both namespaces or configure a real ElectricityMaps API key.
