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

**Verified result**: `68 passed, 6 warnings` (`statsmodels` `divide by zero` RuntimeWarning on constant-series edge case — caught safely by fallback).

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

**Assumptions, Limitations, and `data_source` Scope**:
- Fixed `10 W` power per replica (`WATTS_PER_REPLICA`); ignores host idle power and non-linear CPU power draw.
- Carbon fixture is synthetic (unless `ELECTRICITY_MAPS_API_KEY` is configured).
- Cost curve is simulated (no real cloud billing).
- **`data_source` field in CSV/JSON outputs**: `scripts/evaluate.py` writes `"data_source": "PROMETHEUS_MEASURED"` on each namespace row to indicate that Prometheus returned live telemetry (`avg_request_rate_rps` is non-null) rather than `--dry-run` synthetic placeholders (`DRY_RUN_SYNTHETIC`). Within those live rows, replica counts, request rates, latency, and error rates are **MEASURED** from Prometheus, `pod_hours` is **ESTIMATED**, `estimated_carbon_gco2_synthetic` (and `carbon_rate_gco2_kwh_used`) are **SYNTHETIC / FIXTURE-BASED**, and `estimated_cost_usd_simulated` (and `cost_rate_usd_hr_used`) are **SIMULATED**.

---

## Final Verified Evaluation Results (2026-12-13)

### Suite 1 (Headline): Open-Loop Spike (`load-tests/spike-arrival-rate.js`)
Equivalent offered load (`90s@1 → 60s@14 → 120s@14 → 60s@1 → 60s@1 req/s`, `390 s` / `6.5 min`, `2,730` scheduled arrivals, `STRESS_MS=100`, `results/evaluation_results.*`):

| Metric | Custom (`autoscaler`) | HPA (`autoscaler-baseline`) | Diff | Data Type |
|---|---:|---:|---:|---|
| Completed Requests (`k6`) | `2,721` (`0` failed, `8` dropped iters) | `2,729` (`0` failed, `0` dropped iters) | `-0.3%` | **MEASURED** |
| Client Request Rate (`k6`) | `6.976 req/s` (`390.0 s`) | `6.989 req/s` (`390.5 s`) | `-0.2%` | **MEASURED** |
| Avg Request Rate (Prometheus) | `8.085 req/s` | `8.228 req/s` | `-1.7%` | **MEASURED** |
| p95 Latency (Prometheus) | `0.9637 s` | `0.2452 s` | `+293.0%` | **MEASURED** |
| p95 Latency (`k6` client-side) | `2.1900 s` | `0.3823 s` | `+472.9%` | **MEASURED** |
| Error Rate (Prometheus) | `0.0000 req/s` | `0.0000 req/s` | `N/A` | **MEASURED** |
| Avg Replicas (Prometheus) | `4.00` | `4.33` | `-7.6%` | **MEASURED** |
| Pod-Hours | `0.4332` | `0.4689` | `-7.6%` | **ESTIMATED** |
| Carbon (`427.56 gCO2/kWh`, `10W`) | `1.85 gCO2` | `2.00 gCO2` | `-7.5%` (`-7.6%` unrounded) | **SYNTHETIC / ESTIMATED** |
| Cost (`$0.07680/hr/replica`) | `$0.03327` | `$0.03602` | `-7.6%` | **SIMULATED / ESTIMATED** |

Controller decision counts recorded in Prometheus during this run: `defer: 1`, `urgent_scale_up: 2`, `cooldown: 1`, `no_change: 12`.

![Open-Loop Spike Comparison Chart](images/comparison_chart.png)

### Suite 2: Steady Load (`load-tests/steady-load.js`)
Closed-loop `10` VUs for `120 s` hitting `/stress` (`100ms` default) + `/` (`sleep(0.5)`, `results/steady_results.*`):

| Metric | Custom (`autoscaler`) | HPA (`autoscaler-baseline`) | Diff | Source |
|---|---:|---:|---:|---|
| Completed Requests (`k6`) | `1,464` (`0%` failed) | `1,564` (`0%` failed) | `-6.4%` | **MEASURED** |
| Client Request Rate (`k6`) | `12.150 req/s` (`120.5 s`) | `12.877 req/s` (`121.5 s`) | `-5.6%` | **MEASURED** |
| Avg Request Rate (Prometheus) | `4.894 req/s` | `9.306 req/s` | `-47.4%` | **MEASURED** *(see caveat below)* |
| p95 Latency (Prometheus) | `1.9711 s` | `2.0140 s` | `-2.1%` | **MEASURED** |
| p95 Latency (`k6` all requests) | `1.2200 s` | `1.0800 s` | `+13.0%` | **MEASURED** |
| p95 Latency (`k6` `/stress` only) | `1.3100 s` | `1.1000 s` | `+19.1%` | **MEASURED** |
| Avg Replicas (Prometheus) | `3.00` | `2.00` | `+50.0%` | **MEASURED** |
| Pod-Hours | `0.0999` | `0.0666` | `+50.0%` | **ESTIMATED** |
| Carbon (`457.00 gCO2/kWh`, `10W`) | `0.46 gCO2` | `0.30 gCO2` | `+53.3%` (`+50.0%` unrounded) | **SYNTHETIC / ESTIMATED** |
| Cost (`$0.07442/hr/replica`) | `$0.00743` | `$0.00496` | `+49.8%` (`+50.0%` unrounded) | **SIMULATED / ESTIMATED** |

![Steady Load Comparison Chart](images/steady_chart.png)

### Suite 3: Daily Cycle (`load-tests/daily-cycle.js`)
Closed-loop `4 → 15 → 12 → 28 → 6 → 0` VUs over `300 s` (`STRESS_MS=120`, `sleep(0.3)`, `results/daily_cycle_results.*`):

| Metric | Custom (`autoscaler`) | HPA (`autoscaler-baseline`) | Diff | Source |
|---|---:|---:|---:|---|
| Completed Requests (`k6`) | `3,549` (`0%` failed) | `2,980` (`0%` failed) | `+19.1%` | **MEASURED** |
| Client Request Rate (`k6`) | `11.820 req/s` (`300.3 s`) | `9.934 req/s` (`300.0 s`) | `+19.0%` | **MEASURED** |
| Avg Request Rate (Prometheus) | `12.416 req/s` | `10.545 req/s` | `+17.7%` | **MEASURED** |
| p95 Latency (Prometheus) | `2.0292 s` | `2.2629 s` | `-10.3%` | **MEASURED** |
| p95 Latency (`k6` client-side) | `1.3900 s` | `1.6800 s` | `-17.3%` | **MEASURED** |
| Avg Replicas (Prometheus) | `4.80` | `4.20` | `+14.3%` | **MEASURED** |
| Pod-Hours | `0.3998` | `0.3499` | `+14.3%` | **ESTIMATED** |
| Carbon (`417.92 gCO2/kWh`, `10W`) | `1.67 gCO2` | `1.46 gCO2` | `+14.4%` | **SYNTHETIC / ESTIMATED** |
| Cost (`$0.07743/hr/replica`) | `$0.03096` | `$0.02709` | `+14.3%` | **SIMULATED / ESTIMATED** |

![Daily Cycle Comparison Chart](images/daily_cycle_chart.png)

### Suite 4 (Archived): Closed-Loop Saturation Spike (`results/archive/spike-v1/`)
Preserved unmodified from the initial `spike-load.js` run (`40` VUs, `420 s`, `STRESS_MS=200`, `sleep(0.2)`, prior to HPA probe-timeout parity fix and prior to endpoint filtering in `evaluate.py`, using `duration_hours=0.12` and default rates `300.0 gCO2/kWh` / `$0.0500/hr`):

| Metric | Custom (`autoscaler`) | HPA (`autoscaler-baseline`) | Diff | Source |
|---|---:|---:|---:|---|
| Completed Requests (`k6`) | `5,241` (`0.00%` err, `0` pod restarts) | `3,786` (`0.18%` err, `2` restarts/pod) | `+38.4%` | **MEASURED** |
| Client Request Rate (`k6`) | `12.469 req/s` (`420.3 s`) | `9.006 req/s` (`420.4 s`) | `+38.5%` | **MEASURED** |
| Avg Request Rate (Prometheus, unfiltered) | `13.027 req/s` | `8.006 req/s` | `+62.7%` | **MEASURED** |
| p95 Latency (Prometheus, unfiltered) | `2.2930 s` | `2.3318 s` | `-1.7%` | **MEASURED** |
| p95 Latency (`k6` client-side) | `2.4100 s` | `4.9500 s` | `-51.3%` | **MEASURED** |
| Avg Replicas (Prometheus) | `4.57` | `4.14` | `+10.4%` | **MEASURED** |
| Pod-Hours (`duration_hours=0.12`) | `0.5484` | `0.4968` | `+10.4%` | **ESTIMATED** |
| Carbon (`300.0 gCO2/kWh`, `10W`) | `1.65 gCO2` | `1.49 gCO2` | `+10.7%` (`+10.4%` unrounded) | **SYNTHETIC / ESTIMATED** |
| Cost (`$0.0500/hr/replica`) | `$0.02742` | `$0.02484` | `+10.4%` | **SIMULATED / ESTIMATED** |

### Calculation, Rounding, and Window Transparency Notes

1. **Unrounded vs. Rounded Display Arithmetic**:
   - `scripts/evaluate.py` multiplies unrounded `pod_hours` and unrounded Prometheus signal averages before rounding outputs (`pod_hours` to 4 decimals, carbon to 2 decimals, cost to 5 decimals).
   - Consequently, in Suite 1 HPA (`results/evaluation_results.json`), `0.4689 × $0.07680 = $0.03601152` rounds to `$0.03601` from displayed inputs, whereas the unrounded intermediate product (`0.468939 × ~0.07680...`) rounded to the stored `$0.03602`.
   - Two-decimal rounding of small carbon values also causes slight percentage-diff shifts relative to `pod_hours`: Suite 1 carbon (`1.85` vs `2.00 gCO2`) shows `-7.5%` rounded vs `-7.6%` unrounded (`1.8522` vs `2.0050`), and Suite 2 carbon (`0.46` vs `0.30 gCO2`) shows `+53.3%` rounded vs `+50.0%` unrounded (`0.4565` vs `0.3044`).
2. **Prometheus `avg_request_rate_rps` vs. `k6` Request Count / Duration**:
   - `evaluate.py` computes `avg_over_time(sum(rate(http_requests_total[1m]))[window_mins:])` with `window_mins = max(1, int(round(duration_hours * 60)))`.
   - **Suite 1 (`spike-arrival-rate.js`)**: `0.1083 h` (`6.5 min`) rounded to `window_mins = 6` (`6m`), evaluated `20s` after `k6` finished — shifting the `6m` window so it dropped the first `~50s` of `1 req/s` idle traffic while the `1m` `rate()` window retained peak samples into the `20s` post-test tail, yielding `~8.1–8.2 req/s` in Prometheus vs `~6.98 req/s` over the full `390s` `k6` run.
   - **Suite 2 (`steady-load.js`)**: `steady-load.js` ran for `120s` (`window_mins = 2m`) without a post-test scrape wait. In `autoscaler`, `sample-workload` scaled `1 → 3` replicas mid-test; newly started Pods had fewer `15s` scrapes and `rate(...[1m])` ramped from `0`, causing Prometheus to report `4.894 req/s` vs `k6`'s actual `12.150 req/s`.
   - **Suite 3 (`daily-cycle.js`)**: `300s` (`5m`) evaluated `20s` post-test yields `12.416` vs `10.545 req/s` in Prometheus (`11.820` vs `9.934 req/s` in `k6`) due to `rate(...[1m])` smoothing across the ramp/post-test tail.
   - **Suite 4 (`spike-v1` archive)**: Ran before `endpoint!~"/metrics|/health|/ready"` filtering was added to `evaluate.py`, so Prometheus RPS included `/metrics` scrapes and `/health`+`/ready` probes, while HPA Pods had `2` restarts each (counter resets mid-test).
3. **Archived `spike-v1` Duration and String Formatting Discrepancy**:
   - `spike-load.js` stages total `420 s` (`0.1167 h`), whereas `results/archive/spike-v1/evaluation_results.json` used `--duration-hours 0.12` (`432 s`), scaling both namespaces' `pod_hours` symmetrically by `432 / 420`.
   - The archived `carbon_calculation` and `cost_calculation` text strings formatted `pod_hours` with `:.2f` (`"0.55 pod-hours..."` / `"0.50 pod-hours..."`), whereas the numeric `estimated_carbon_gco2_synthetic` (`1.65` / `1.49`) and `estimated_cost_usd_simulated` (`0.02742` / `0.02484`) were computed from `0.5484` and `0.4968` (fixed to `:.4f` in Suites 1–3; archived files preserved unmodified).

---

## Live Decision Path & Forecast Accuracy Verification

- **Urgent Scaling (`URGENT_SCALE_UP`)**: Verified across spike and daily runs (`1 → 3 → 5` and `1 → 4 → 5`), overriding cooldown (`60s` remaining) and elevated carbon/cost (`418–476 gCO2/kWh`, `$0.071–$0.077/hr`).
- **Non-Urgent Deferral (`DEFER`)**: Verified live at `72.9%` and `79.3%` normalized CPU (`carbon=466.7–467.7`, `cost=$0.0727–$0.0729`) AND during the open-loop `spike-arrival-rate.js` ramp (`defer: 1`).
- **Forecasting Accuracy (`SES`)**:
  - Live Prometheus 30-min series (`n=31`, `0.222–19.673 req/s`): `method=ses`, `MAE = 9.0285`, `RMSE = 11.6591` (holdout across sharp post-spike drop).
  - Synthetic sinusoidal `/accuracy` benchmark: `method=ses`, `mae_rolling = 4.2694`, `rmse_rolling = 5.2179`.
