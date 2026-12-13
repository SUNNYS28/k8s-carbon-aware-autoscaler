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
Open-loop `ramping-arrival-rate` (`1 → 14 → 1 req/s`, `390 s` / `6.5 min`, `STRESS_MS=100`, equal probe timeouts, `results/evaluation_results.*`):

| Metric | Custom (`autoscaler`) | HPA (`autoscaler-baseline`) | Diff | Source |
|---|---:|---:|---:|---|
| Offered / Completed Requests (`k6`) | `2,721` (`6.976/s`, `0%` err) | `2,729` (`6.989/s`, `0%` err) | `-0.3%` (`-0.2%` rate) | **MEASURED** |
| Avg Request Rate (Prometheus) | `8.085 req/s` | `8.228 req/s` | `-1.7%` | **MEASURED** |
| p95 Latency (Prometheus) | `0.9637 s` | `0.2452 s` | `+293.0%` | **MEASURED** |
| p95 Latency (`k6` client-side) | `2.1900 s` | `0.3823 s` | `+472.9%` | **MEASURED** |
| Error Rate | `0.0000 req/s` | `0.0000 req/s` | — | **MEASURED** |
| Avg Replicas (Prometheus) | `4.00` | `4.33` | `-7.6%` | **MEASURED** |
| Pod-Hours | `0.4332` | `0.4689` | `-7.6%` | **ESTIMATED** |
| Carbon (`427.56 gCO2/kWh`, `10W`) | `1.85 gCO2` | `2.00 gCO2` | `-7.5%` (`-7.6%` unrounded) | **SYNTHETIC / ESTIMATED** |
| Cost (`$0.07680/hr/replica`) | `$0.03327` | `$0.03602` | `-7.6%` | **SIMULATED / ESTIMATED** |

- **Controller decisions recorded**: `defer: 1`, `urgent_scale_up: 2`, `cooldown: 1`, `no_change: 12`.
- **Trade-off**: Under identical open-loop offered traffic, `carbon-controller` used `7.6%` fewer pod-hours (and lower synthetic carbon / simulated cost), while HPA reacted faster to the ramp (`15s` sync vs controller `60s` loop), yielding lower transient ramp-up p95 latency.

### 2. Additional Load Suites (Closed-Loop VUs)
- **`steady-load.js`** (`10` VUs, `120s`, hits `/stress` + `/`, `results/steady_results.*`): `0.00%` errors on both; Custom `12.150 req/s` `k6` (`1,464` reqs, `-6.4%` count / `-5.6%` rate vs HPA `1,564` reqs at `12.877 req/s`). Prometheus `avg_request_rate_rps` reported `4.894` vs `9.306 req/s` (`-47.4%`) due to `2m` window scrape/scaling lag (`1 → 3` Pods, no post-test scrape wait). Prometheus p95: `1.9711 s` vs `2.0140 s` (`-2.1%`); `k6` overall p95: `1.22 s` vs `1.08 s` (`+13.0%`); `k6` `/stress` p95: `1.31 s` vs `1.10 s` (`+19.1%`). Avg replicas `3.00` vs `2.00` (`+50.0%`), `0.0999` vs `0.0666` pod-hrs (`+50.0%`), `0.46` vs `0.30 gCO2` (`+53.3%` rounded / `+50.0%` unrounded [SYNTHETIC]), `$0.00743` vs `$0.00496` (`+49.8%` [SIMULATED]).
- **`daily-cycle.js`** (`4 → 15 → 12 → 28 → 6 → 0` VUs, `300s`, `results/daily_cycle_results.*`): `0.00%` errors on both; Custom `3,549` reqs (`11.820/s` `k6`, `+19.1%` count / `+19.0%` rate; `12.416/s` Prom, `+17.7%`) vs HPA `2,980` reqs (`9.934/s` `k6`; `10.545/s` Prom). Prometheus p95: `2.0292 s` vs `2.2629 s` (`-10.3%`); `k6` p95: `1.39 s` vs `1.68 s` (`-17.3%`). Avg replicas `4.80` vs `4.20` (`+14.3%`), `0.3998` vs `0.3499` pod-hrs (`+14.3%`), `1.67` vs `1.46 gCO2` (`+14.4%` [SYNTHETIC]), `$0.03096` vs `$0.02709` (`+14.3%` [SIMULATED]).
- **Archived Closed-Loop Spike (`results/archive/spike-v1/`)**: Preserved from initial `spike-load.js` run (`40` VUs, `420 s`, `duration_hours=0.12` [`432 s`], pre-probe-parity fix & pre-endpoint-filter PromQL, using default `300.0 gCO2/kWh` & `$0.0500/hr`): Custom `5,241` reqs (`12.469/s` `k6`, `0.00%` err, `0` restarts; `13.027/s` Prom) vs HPA `3,786` reqs (`9.006/s` `k6`, `0.18%` err, `2` restarts/pod; `8.006/s` Prom). Prometheus p95: `2.2930 s` vs `2.3318 s` (`-1.7%`); `k6` p95: `2.41 s` vs `4.95 s` (`-51.3%`). Avg replicas `4.57` vs `4.14` (`+10.4%`), `0.5484` vs `0.4968` pod-hrs (`+10.4%`; archived formula text prints `0.55`/`0.50`), `1.65` vs `1.49 gCO2` (`+10.7%` rounded [SYNTHETIC]), `$0.02742` vs `$0.02484` (`+10.4%` [SIMULATED]).

*(See [docs/TESTING_AND_EVALUATION.md](docs/TESTING_AND_EVALUATION.md) for full rounding, PromQL window, and `data_source` scope transparency notes.)*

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
