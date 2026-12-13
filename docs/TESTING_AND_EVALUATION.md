# Testing and Evaluation Guide

## Test Strategy

This project uses three levels of testing:

| Level | Tool | What is tested | Can run offline? |
|---|---|---|---|
| Unit tests | pytest | Policy logic, forecasting, signal providers | Yes |
| Integration checks | curl / pytest | API endpoints respond correctly | Needs cluster |
| Load tests + eval | k6 + evaluate.py | End-to-end scaling comparison | Needs cluster + load |

---

## Unit Tests

**Location**: `tests/`

**Run**:
```bash
source .venv/bin/activate
python -m pytest tests/ -v
```

**Expected**: 60 passed, 6 warnings (statsmodels divide-by-zero on constant series edge case — benign)

### test_policy.py (28 tests)

Tests the scaling policy (`controller/policy.py`) in isolation. Covers:

| Test class | What it verifies |
|---|---|
| `TestUrgentScaleUp` | Urgent scaling always fires; overrides cooldown; not blocked by high carbon/cost |
| `TestNormalScaleUp` | Scale-up fires when load > threshold and no defer conditions |
| `TestDeferral` | Deferral when both signals high; expiry after max_deferral_seconds |
| `TestCooldown` | No action during cooldown window; urgency overrides cooldown |
| `TestScaleDown` | Scale-down when both current and forecast are low |
| `TestForecastFallback` | Correct behavior when forecast is None |
| `TestReplicaBounds` | Never exceeds max_replicas or drops below min_replicas |
| `TestNoChange` | Stays stable in normal operating band |
| `TestDecisionAttributes` | Decision always has a reason string |

### test_forecaster.py (20 tests)

Tests the forecasting logic (`forecasting-service/forecaster.py`). Covers:

| Test class | What it verifies |
|---|---|
| `TestForecastBasic` | Empty → zero fallback; short → mean fallback; long → SES; non-negative output |
| `TestHorizonSteps` | 1-step vs multi-step horizon; CI grows with horizon |
| `TestEvaluation` | MAE/RMSE computed when evaluate=True; absent when False |
| `TestComputeAccuracy` | Perfect predictions → 0 error; constant error; RMSE >= MAE |
| `TestMinHistoryPoints` | Boundary at exactly MIN_HISTORY_POINTS |

### test_carbon_cost.py (16 tests)

Tests carbon and cost providers. Covers:

| Test class | What it verifies |
|---|---|
| `TestCarbonProvider` | Fixture works without API key; realistic range; 24h profile structure; source label |
| `TestCostProvider` | Positive value; simulated source label; varies by hour; 24h profile |

---

## Integration Checks

After deploying (`bash scripts/build-and-deploy.sh`), verify services manually:

```bash
# 1. Sample workload
curl http://localhost:8000/health | python3 -m json.tool
curl http://localhost:8000/metrics | grep http_requests_total

# 2. Forecasting service
curl -X POST http://localhost:8010/predict \
  -H "Content-Type: application/json" \
  -d '{"observations":[10,12,11,14,16,18,20,22,21,19],"horizon_steps":1}' \
  | python3 -m json.tool

# 3. Carbon/cost service
curl http://localhost:8020/signals | python3 -m json.tool
curl http://localhost:8020/carbon/profile | python3 -m json.tool

# 4. Controller metrics
kubectl port-forward -n autoscaler svc/carbon-controller-metrics 8090:8080
curl http://localhost:8090/metrics | grep controller_
```

---

## Load Test Design

**Tool**: k6 (JavaScript)

**Scripts**:

| Script | Duration | VU Pattern | Purpose |
|---|---|---|---|
| `load-tests/steady-load.js` | 8 minutes | Ramp up → hold at 50 VU → ramp down | Baseline comparison |
| `load-tests/spike-load.js` | 10 minutes | Low → spike to 200 VU → back to low | Test urgent scaling |

**Run**:
```bash
# Requires: kubectl port-forward -n autoscaler svc/sample-workload 8000:8000

k6 run load-tests/steady-load.js
k6 run load-tests/spike-load.js
```

For a fair comparison:
1. Run steady-load.js against `autoscaler-baseline` (HPA namespace, port 8001)
2. Run same script against `autoscaler` (custom controller namespace, port 8000)
3. Record metrics from both with `python scripts/evaluate.py`

---

## Evaluation Metrics

### Measured (from Prometheus)
- **avg_request_rate_rps**: Average requests/second during test window
- **p95_latency_seconds**: 95th-percentile response time
- **error_rate_rps**: Error rate (5xx or network errors per second)
- **avg_replicas**: Average number of running replicas during test

### Estimated (calculated from measured + formula)
- **pod_hours**: avg_replicas × duration_hours
- **estimated_carbon_gco2_synthetic**: pod_hours × 10W × 300 gCO2/kWh / 1000
  - SYNTHETIC: uses fixture midpoint (300 gCO2/kWh), not real grid data
- **estimated_cost_usd_simulated**: pod_hours × $0.05/hr/replica
  - SIMULATED: not real cloud pricing

### Formulas

```
pod_hours = avg_replicas × duration_hours

carbon_gco2 = pod_hours × watts_per_replica × carbon_gco2_kwh / 1000
  where watts_per_replica = 10W (assumed; configure with WATTS_PER_REPLICA)
  and carbon_gco2_kwh = 300 gCO2eq/kWh (fixture midpoint; SYNTHETIC)

cost_usd = pod_hours × cost_per_replica_hour
  where cost_per_replica_hour = $0.05/hr (simulated; SIMULATED)
```

---

## Running the Evaluation Script

```bash
source .venv/bin/activate

# Real evaluation (needs Prometheus port-forwarded on 9090)
python scripts/evaluate.py \
  --prometheus-url http://localhost:9090 \
  --duration-hours 0.5

# Dry-run (generates labeled synthetic examples, no cluster needed)
python scripts/evaluate.py --dry-run

# Custom output directory
python scripts/evaluate.py --dry-run --output-dir my-results/
```

Output files:
- `results/evaluation_results.csv` — side-by-side comparison table
- `results/evaluation_results.json` — full JSON with formulas
- `results/comparison_chart.png` — bar chart with labeled synthetic/simulated markers

---

## Interpreting Results

**What is a good outcome?**

The custom controller should show **comparable latency and error rate** to the HPA baseline (equal or better performance) with **fewer average replicas** during periods of high carbon/cost signals.

**What is NOT a good outcome?**

- Lower replicas + significantly higher latency = trading user experience for carbon savings (unacceptable)
- Lower replicas + higher error rate = the safety mechanism failed (unacceptable)

**Important caveats**:
1. All cost/carbon "savings" are ESTIMATED from SYNTHETIC/SIMULATED inputs, not from real energy bills or real grid data.
2. The workload is trivial (FastAPI + optional CPU stress). Real savings in production would differ.
3. The 60-second loop interval means the controller is less reactive than the HPA's ~15-second check.
4. A dry-run comparison chart shows synthetic example values — these are illustrative, not actual results.

---

## Known Test Caveats

1. **statsmodels RuntimeWarning**: `divide by zero encountered in log` on constant time series (all values equal). This is a statsmodels internal warning and does not affect correctness — the forecaster's exception handler catches the fitting failure and returns a mean fallback.

2. **Prometheus history**: Forecasting tests use in-memory mock data. The real integration path (Prometheus PromQL) requires a running cluster and is not exercised by unit tests.

3. **Kubernetes API tests**: Controller tests that require `kubectl patch` are not included in unit tests (they require a cluster). The policy logic itself is fully tested without Kubernetes.

---

## Forecast Accuracy Measurement

To measure forecast accuracy on real Prometheus data after a load test:

```bash
# Port-forward Prometheus first
source .venv/bin/activate

python3 - << 'PYEOF'
import json, urllib.request, urllib.parse

PROM = "http://localhost:9090"
QUERY = 'rate(http_requests_total{namespace="autoscaler"}[1m])'
params = urllib.parse.urlencode({"query": QUERY, "step": "60"})
url = f"{PROM}/api/v1/query_range?{params}&start=now-1h&end=now"
# (adjust start/end as needed)

import sys
sys.path.insert(0, "forecasting-service")
from forecaster import forecast

# Assume you have a list of historical observations from Prometheus
observations = [5.2, 5.8, 6.1, 8.3, 12.1, 18.4, 22.0, 19.5, 15.2, 11.0]
result = forecast(observations, evaluate=True)
print(f"MAE:  {result.mae}")
print(f"RMSE: {result.rmse}")
print(f"Method: {result.method}")
PYEOF
```
