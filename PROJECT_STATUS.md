# PROJECT_STATUS.md — Cost/Carbon-Aware Kubernetes Autoscaler

**Last updated**: 2026-12-13  
**Current model**: Gemini 4 Hydrogen (continued from Claude Sonnet 4.6 checkpoint `94a8ecd`)

---

## Current Status: COMPLETE & VERIFIED (All Suites Evaluated + Documentation Finalized)

---

## Component Status

| Component | Classification | Notes |
|---|---|---|
| Sample workload (`sample-workload/`) | **Complete and verified** | FastAPI service (`v2`, `linux/arm64`) in `autoscaler` & `autoscaler-baseline`; `/health`, `/ready`, `/metrics`, `/stress`, `/pi` verified. Probe timeouts aligned between both namespaces. |
| Forecasting service (`forecasting-service/`) | **Complete and verified** | `statsmodels==0.14.4` + `pandas<3.0`; `SimpleExpSmoothing` (`statsmodels_available=true`) querying `sum(rate(http_requests_total{namespace="autoscaler"}[1m]))`. |
| Carbon & cost service (`carbon-cost-service/`) | **Complete and verified** | `/signals`, `/carbon`, `/cost`, `/carbon/profile`, `/cost/profile` running in `autoscaler`; 24h fixture (`280–480 gCO2eq/kWh`, mean `381.25`) + simulated cost (`$0.03–$0.08/hr`, mean `$0.055`). |
| Custom controller (`controller/`) | **Complete and verified** | `carbon-controller` reconciling every 60s with normalized RPS forecast parsing (`parse_forecast_response`), least-privilege RBAC, JSON logs, `:8080/metrics`. |
| Baseline HPA (`k8s-manifests/hpa-baseline.yaml`) | **Complete and verified** | `sample-workload-hpa` (`cpu: <val>%/70%`, `min=1`, `max=5`) verified under steady, daily-cycle, closed-loop spike, and open-loop arrival-rate spike tests. |
| Prometheus & ServiceMonitors | **Complete and verified** | All 5 `ServiceMonitor` targets in `autoscaler` and `autoscaler-baseline` confirmed `up` via `/api/v1/targets`. |
| Grafana Dashboard | **Complete and verified** | ConfigMap `autoscaler-dashboard` (`grafana_dashboard=1`) in `monitoring`; `Carbon-Aware Autoscaler — Comparison Dashboard` (`carbon-autoscaler-v1`, 14 panels) confirmed via Grafana API. |
| Unit tests (`tests/`) | **Complete and verified** | 63/63 passing (`pytest tests/ -v`), including `test_controller_forecast.py`. |
| Linting (`ruff`) | **Complete and verified** | `ruff check .` passes with 0 errors. |
| Load tests & Evaluation | **Complete and verified** | All 4 evaluations completed: open-loop `spike-arrival-rate.js` (headline equivalent offered traffic), `steady-load.js`, `daily-cycle.js`, and archived closed-loop `spike-load.js` (`results/archive/spike-v1/`). |
| Documentation | **Complete and verified** | `README.md`, `PROJECT_PLAN.md`, `PROJECT_STATUS.md`, `HANDOVER_REPORT.md`, `docs/*.md`, `docs/adr/`, `docs/images/`. |

---

## Verified Evaluation Summary (2026-12-13)

### 1. Headline Comparison — Equivalent Offered Traffic (`load-tests/spike-arrival-rate.js`)
Open-loop `ramping-arrival-rate` (`1 → 14 → 1 req/s`, `6.5 min`, `STRESS_MS=100`, equal probe timeouts, `results/evaluation_results.*`):

| Metric | Custom (`autoscaler`) | HPA (`autoscaler-baseline`) | Diff | Source |
|---|---:|---:|---:|---|
| Offered / Completed Requests (k6) | `2,721` (`6.98/s`, 0% err) | `2,729` (`6.99/s`, 0% err) | `-0.3%` | **MEASURED** |
| Avg Request Rate (Prometheus) | `8.085 req/s` | `8.228 req/s` | `-1.7%` | **MEASURED** |
| p95 Latency (Prometheus / k6) | `0.9637 s` / `2.19 s` | `0.2452 s` / `0.382 s` | `+293%` / `+473%` | **MEASURED** |
| Error Rate | `0.0000 req/s` | `0.0000 req/s` | — | **MEASURED** |
| Avg Replicas (Prometheus) | `4.00` | `4.33` | `-7.6%` | **MEASURED** |
| Pod-Hours | `0.4332` | `0.4689` | `-7.6%` | **ESTIMATED** |
| Carbon (`427.56 gCO2/kWh`, `10W`) | `1.85 gCO2` | `2.00 gCO2` | `-7.5%` | **SYNTHETIC / ESTIMATED** |
| Cost (`$0.07680/hr/replica`) | `$0.03327` | `$0.03602` | `-7.6%` | **SIMULATED / ESTIMATED** |

- **Controller decisions recorded**: `defer: 1`, `urgent_scale_up: 2`, `cooldown: 1`, `no_change: 12`.
- **Trade-off**: Under identical open-loop offered traffic, `carbon-controller` used `7.6%` fewer pod-hours (and lower synthetic carbon / simulated cost), while HPA reacted faster to the ramp (`15s` sync vs controller `60s` loop), yielding lower transient ramp-up p95 latency.

### 2. Additional Load Suites (Closed-Loop VUs)
- **`steady-load.js`** (`10` VUs, `120s`, `results/steady_results.*`): `0.00%` errors on both; Custom `12.15 req/s` k6 (`1,464` reqs, `1.22s` p95, `3.0` avg replicas, `0.0999` pod-hrs, `0.46 gCO2` [SYNTHETIC], `$0.00743` [SIMULATED]) vs HPA `12.88 req/s` k6 (`1,564` reqs, `1.08s` p95, `2.0` avg replicas, `0.0666` pod-hrs, `0.30 gCO2` [SYNTHETIC], `$0.00496` [SIMULATED]).
- **`daily-cycle.js`** (`4 → 15 → 12 → 28 → 6 → 0` VUs, `300s`, `results/daily_cycle_results.*`): `0.00%` errors on both; Custom `12.416 req/s` Prometheus (`3,549` reqs, `1.39s` k6 p95, `2.0292s` Prom p95, `4.80` avg replicas, `0.3998` pod-hrs, `1.67 gCO2` [SYNTHETIC], `$0.03096` [SIMULATED]) vs HPA `10.545 req/s` Prometheus (`2,980` reqs, `1.68s` k6 p95, `2.2629s` Prom p95, `4.20` avg replicas, `0.3499` pod-hrs, `1.46 gCO2` [SYNTHETIC], `$0.02709` [SIMULATED]).
- **Archived Closed-Loop Spike (`results/archive/spike-v1/`)**: Preserved from earlier `spike-load.js` run (`40` VUs, pre-probe-parity fix): Custom `5,241` reqs (`0.00%` err, `0` restarts, `4.57` avg replicas) vs HPA `3,786` reqs (`0.18%` err, `2` restarts/pod, `4.14` avg replicas).

### 3. Live Decision Paths & Forecast Accuracy
- **Urgent Scaling (`URGENT_SCALE_UP`)**: Verified across all spike/daily runs (`1 → 3 → 5` and `1 → 4 → 5`), overriding cooldown and elevated carbon/cost.
- **Non-Urgent Deferral (`DEFER`)**: Verified live at `72.9%` and `79.3%` load (`carbon > 200`, `cost > $0.06`) AND during the open-loop `spike-arrival-rate.js` ramp (`defer: 1`).
- **Forecasting Accuracy (`SES`)**: Live Prometheus 30-min (`n=31`, `0.222–19.673 req/s`): `MAE = 9.0285`, `RMSE = 11.6591`; synthetic `/accuracy`: `mae_rolling = 4.2694`, `rmse_rolling = 5.2179`.

---

## Remaining Limitations / Optional Manual Steps

- Carbon intensity defaults to the 24-hour fixture (`FIXTURE`) unless `ELECTRICITY_MAPS_API_KEY` is provided via a Kubernetes Secret.
- Compute cost is strictly `SIMULATED` via a sinusoidal UTC curve (`$0.03–$0.08/hr`).
- Power draw assumes a fixed linear `10 W` per replica (`WATTS_PER_REPLICA`), excluding host idle power.
- Optional teardown when done: `bash scripts/teardown.sh` (or `--full` to delete the k3d cluster).
