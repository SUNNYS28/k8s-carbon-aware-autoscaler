# Testing and Evaluation Guide

## Test Strategy

This project uses three levels of verification:

| Level | Tool | What is tested | Can run offline? |
|---|---|---|---|
| Unit tests | `pytest` | Policy logic, forecast normalization, SES forecaster, signal providers | Yes |
| Integration checks | `curl` / Kubernetes API | Pod health, `/predict`, `/signals`, Prometheus targets, Grafana dashboard | Needs cluster |
| Load tests & evaluation | `k6` + `scripts/evaluate.py` | End-to-end scaling comparison against baseline HPA | Needs cluster |

---

## Unit Tests (`tests/`)

**Run**:
```bash
source .venv/bin/activate
python -m pytest tests/ -v
```

**Verified result**: `63 passed, 6 warnings` (`statsmodels` `divide by zero` RuntimeWarning on constant-series edge case — caught safely by fallback).

- `tests/test_policy.py` (24 tests): Urgent scaling, cooldown override, carbon+cost deferral, deferral expiry, conservative scale-down, forecast `None` fallback, replica bounds.
- `tests/test_controller_forecast.py` (3 tests): `parse_forecast_response()` RPS normalization by capacity, ignoring `synthetic_fallback`, negative clamping.
- `tests/test_forecaster.py` (20 tests): SES forecasting, mean/zero fallbacks, multi-step CI width, `compute_accuracy()` MAE/RMSE.
- `tests/test_carbon_cost.py` (16 tests): Deterministic 24h carbon fixture, simulated cost curve range/variation, explicit `FIXTURE`/`SIMULATED` labels.

---

## Load Test Scripts (`load-tests/`)

| Script | Mode | Pattern | Purpose |
|---|---|---|---|
| `load-tests/spike-arrival-rate.js` | **Open-loop** (`ramping-arrival-rate`) | `1 → 14 → 1 req/s` (`6.5 min`, `STRESS_MS=100`) | **Primary equivalent-traffic comparison** |
| `load-tests/steady-load.js` | Closed-loop (`10` VUs) | Constant 10 VUs (`2 min`, `STRESS_MS=100`) | Steady saturation comparison |
| `load-tests/daily-cycle.js` | Closed-loop (`0–28` VUs) | `4 → 15 → 12 → 28 → 6 → 0` VUs (`5 min`, `STRESS_MS=120`) | Ramp, plateau, evening peak, cool-down |
| `load-tests/spike-load.js` | Closed-loop (`0–40` VUs) | `0 → 5 → 40 → 5 → 0` VUs (`7 min`, `STRESS_MS=200`) | Saturation burst & urgent scaling stress test |

### Methodology Audit: Why Open-Loop Arrival Rate Matters

1. **Closed-loop VU back-pressure**: In closed-loop `k6` VU tests (`spike-load.js`, `daily-cycle.js`), each VU waits for the previous response before sleeping. When one strategy has higher latency or pod restarts, the client sends *fewer* total requests (e.g., in archived `spike-v1`, HPA received `3,786` requests while Custom received `5,241`).
2. **Equivalent offered traffic (`spike-arrival-rate.js`)**: Switching to `ramping-arrival-rate` decouples request arrival rate from response latency so **both** HPA and Custom Controller receive the exact same offered request schedule (`2,729` vs `2,721` requests, `0.00%` failed).
3. **Probe parity**: `k8s-manifests/hpa-baseline.yaml` originally omitted `timeoutSeconds` on liveness/readiness probes (defaulting to `1s`), whereas `sample-workload-deployment.yaml` used `5s`/`3s`. Aligning both deployments eliminated spurious liveness restarts under load.
4. **Application-only PromQL filtering**: `scripts/evaluate.py` filters `endpoint!~"/metrics|/health|/ready"` so Prometheus scrape and kubelet probe traffic (`< 5 ms`) does not dilute application `p95` latency or inflate RPS.

---

## Data Classification & Estimation Formulas

| Category | Metrics | Source / Formula |
|---|---|---|
| **MEASURED** | Request rate (`req/s`), `p95` latency (`s`), error rate, replica counts, controller decisions | Queried directly from Prometheus (`/api/v1/query`) and `k6` summaries |
| **ESTIMATED** | `pod_hours` | `avg_replicas × duration_hours` |
| **FIXTURE / SYNTHETIC** | Carbon intensity (`gCO2eq/kWh`) & `estimated_carbon_gco2_synthetic` | Deterministic 24h fixture (`280–480`, mean `381.25 gCO2eq/kWh`) × `pod_hours × 10 W / 1000` |
| **SIMULATED** | Compute cost (`$/hr/replica`) & `estimated_cost_usd_simulated` | Sinusoidal UTC curve (`$0.03–$0.08/hr`, mean `$0.055/hr`) × `pod_hours` |

**Assumptions & Limitations**:
- Fixed `10 W` power per replica (`WATTS_PER_REPLICA`); ignores host idle power and non-linear CPU power draw.
- Carbon fixture is synthetic (unless `ELECTRICITY_MAPS_API_KEY` is configured).
- Cost curve is simulated (no real cloud billing).

---

## Final Verified Evaluation Results (2026-12-13)

### Suite 1 (Headline): Open-Loop Spike (`load-tests/spike-arrival-rate.js`)
Equivalent offered load (`1 → 14 → 1 req/s`, `6.5 min`, `results/evaluation_results.*`):

| Metric | Custom (`autoscaler`) | HPA (`autoscaler-baseline`) | Diff | Data Type |
|---|---:|---:|---:|---|
| Completed Requests (k6) | `2,721` (`6.98/s`) | `2,729` (`6.99/s`) | `-0.3%` | **MEASURED** |
| Avg Request Rate (Prometheus) | `8.085 req/s` | `8.228 req/s` | `-1.7%` | **MEASURED** |
| p95 Latency (Prometheus / k6) | `0.9637 s` / `2.19 s` | `0.2452 s` / `0.382 s` | `+293%` | **MEASURED** |
| Error Rate | `0.00%` (`0.0000 req/s`) | `0.00%` (`0.0000 req/s`) | — | **MEASURED** |
| Avg Replicas (Prometheus) | `4.00` | `4.33` | `-7.6%` | **MEASURED** |
| Pod-Hours | `0.4332` | `0.4689` | `-7.6%` | **ESTIMATED** |
| Carbon (`427.56 gCO2/kWh`, `10W`) | `1.85 gCO2` | `2.00 gCO2` | `-7.5%` | **SYNTHETIC / ESTIMATED** |
| Cost (`$0.07680/hr/replica`) | `$0.03327` | `$0.03602` | `-7.6%` | **SIMULATED / ESTIMATED** |

Controller decision counts recorded in Prometheus during this run: `defer: 1`, `urgent_scale_up: 2`, `cooldown: 1`, `no_change: 12`.

![Open-Loop Spike Comparison Chart](images/comparison_chart.png)

### Suite 2: Steady Load (`load-tests/steady-load.js`)
Closed-loop `10` VUs for `120s` (`results/steady_results.*`):

| Metric | Custom (`autoscaler`) | HPA (`autoscaler-baseline`) | Source |
|---|---:|---:|---|
| k6 Completed Reqs / Rate | `1,464` (`12.15/s`, `0%` err) | `1,564` (`12.88/s`, `0%` err) | **MEASURED** |
| k6 Stress p95 / Overall p95 | `1.31 s` / `1.22 s` | `1.10 s` / `1.08 s` | **MEASURED** |
| Prometheus Avg Replicas / Pod-Hrs | `3.00` / `0.0999` | `2.00` / `0.0666` | **MEASURED / ESTIMATED** |
| Carbon (`457.0 gCO2/kWh`) | `0.46 gCO2` | `0.30 gCO2` | **SYNTHETIC / ESTIMATED** |
| Cost (`$0.07442/hr`) | `$0.00743` | `$0.00496` | **SIMULATED / ESTIMATED** |

*(Note: over a short 2-minute window, Prometheus's 1m `rate()` ramp-up underestimated custom namespace avg RPS at `4.894` vs `k6`'s actual `12.15 req/s`.)*

![Steady Load Comparison Chart](images/steady_chart.png)

### Suite 3: Daily Cycle (`load-tests/daily-cycle.js`)
Closed-loop `4 → 15 → 12 → 28 → 6 → 0` VUs over `300s` (`results/daily_cycle_results.*`):

| Metric | Custom (`autoscaler`) | HPA (`autoscaler-baseline`) | Diff | Source |
|---|---:|---:|---:|---|
| k6 Completed Reqs / Rate | `3,549` (`11.82/s`, `0%` err) | `2,980` (`9.93/s`, `0%` err) | `+19.1%` | **MEASURED** |
| Prometheus Avg RPS | `12.416 req/s` | `10.545 req/s` | `+17.7%` | **MEASURED** |
| Prometheus p95 / k6 p95 | `2.0292 s` / `1.39 s` | `2.2629 s` / `1.68 s` | `-10.3%` / `-17.3%` | **MEASURED** |
| Avg Replicas / Pod-Hours | `4.80` / `0.3998` | `4.20` / `0.3499` | `+14.3%` | **MEASURED / ESTIMATED** |
| Carbon (`417.92 gCO2/kWh`) | `1.67 gCO2` | `1.46 gCO2` | `+14.4%` | **SYNTHETIC / ESTIMATED** |
| Cost (`$0.07743/hr`) | `$0.03096` | `$0.02709` | `+14.3%` | **SIMULATED / ESTIMATED** |

![Daily Cycle Comparison Chart](images/daily_cycle_chart.png)

### Suite 4 (Archived): Closed-Loop Saturation Spike (`results/archive/spike-v1/`)
Preserved from initial `spike-load.js` (`40` VUs, `7 min`, `STRESS_MS=200`, prior to HPA probe-timeout parity fix): Custom served `5,241` reqs (`0.00%` err, `0` restarts, `4.57` avg replicas) vs HPA `3,786` reqs (`0.18%` err, `2` restarts/pod, `4.14` avg replicas).

---

## Live Decision Path & Forecast Accuracy Verification

- **Urgent Scaling (`URGENT_SCALE_UP`)**: Verified across spike and daily runs (`1 → 3 → 5` and `1 → 4 → 5`), overriding cooldown (`60s` remaining) and elevated carbon/cost (`418–476 gCO2/kWh`, `$0.071–$0.077/hr`).
- **Non-Urgent Deferral (`DEFER`)**: Verified live at `72.9%` and `79.3%` normalized CPU (`carbon=466.7–467.7`, `cost=$0.0727–$0.0729`) AND during the open-loop `spike-arrival-rate.js` ramp (`defer: 1`).
- **Forecasting Accuracy (`SES`)**:
  - Live Prometheus 30-min series (`n=31`, `0.222–19.673 req/s`): `method=ses`, `MAE = 9.0285`, `RMSE = 11.6591` (holdout across sharp post-spike drop).
  - Synthetic sinusoidal `/accuracy` benchmark: `method=ses`, `mae_rolling = 4.2694`, `rmse_rolling = 5.2179`.
