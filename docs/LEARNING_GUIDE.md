# Learning Guide: How the Cost/Carbon-Aware Autoscaler Works

This guide explains every component in plain language, traces a complete request through the system, and shows how scaling decisions are made. It is written for a B.Tech student who may be new to Kubernetes or microservices.

---

## 1. What Is Kubernetes and Why Does Autoscaling Matter?

**Kubernetes** is a platform that runs your application in containers across multiple machines. You tell it "I want 3 copies of my app running," and it makes sure 3 are always running — even if one crashes.

**Autoscaling** means automatically changing that number based on current conditions:
- Too much traffic → add more copies (scale up)
- Too little traffic → remove copies to save resources (scale down)

The built-in **Horizontal Pod Autoscaler (HPA)** does this based on CPU or memory. Our project adds three more signals: **workload forecast**, **carbon intensity**, and **cost**.

---

## 2. How a Request Flows Through the System

```
User / k6 load test
        │
        │ HTTP GET/POST to port 8000
        ▼
[Sample Workload Pod]
  - Receives request
  - Optionally does CPU work (stress endpoint)
  - Records request count and duration
  - Returns response
        │
        │ /metrics endpoint (Prometheus format)
        ▼
[Prometheus]
  - Scrapes /metrics every 15 seconds
  - Stores time-series: http_requests_total, latency buckets, etc.
  - Answers PromQL queries
```

Every 60 seconds, the controller runs its loop:

```
[Controller]
  Step 1: "How many replicas are running?" → asks Kubernetes API
  Step 2: "How busy is the workload?" → asks Prometheus
          Query: rate(http_requests_total[2m]) / (replicas × capacity)
  Step 3: "What load is coming soon?" → asks Forecasting Service
          POST /predict with recent observations
  Step 4: "What is carbon/cost right now?" → asks Carbon-Cost Service
          GET /signals
  Step 5: Apply policy logic → decide action
  Step 6: If action requires replica change → patch Deployment
  Step 7: Log decision as JSON, update Prometheus metrics
```

---

## 3. The Forecasting Service Explained

**Why forecast?** The HPA only reacts — it notices high CPU *after* requests are already slow. A forecast notices a trend *before* the traffic spike arrives.

**Simple Exponential Smoothing (SES)**:

```
If you've seen these request rates over the last few minutes:
  [10, 12, 11, 13, 15, 18]

SES says: "The most recent value matters most. Let me smooth out noise."

F(next) = alpha * y(last) + (1 - alpha) * F(previous)

Where alpha is chosen automatically to minimize past prediction errors.
```

For our upward trend: [10, 12, 11, 13, 15, 18] → SES might predict ~20.

**When history is too short** (fewer than 5 points): the service returns the average and adds a warning. This is honest — it does not invent a forecast.

**Accuracy reporting**: The service can split data into training/test sets and compute MAE (Mean Absolute Error) and RMSE (Root Mean Squared Error).

---

## 4. The Carbon Signal Explained

**Carbon intensity** measures how much CO₂ is emitted per unit of electricity (grams CO₂ per kWh). It varies by:
- Time of day (solar panels produce more at midday → lower carbon)
- Region (wind farms, coal plants, etc.)

This project uses:

**Option A (default)**: A deterministic **24-hour fixture**:
```
Hour 0 (midnight): 380 gCO2/kWh  ← fossil baseload
Hour 12 (noon):    290 gCO2/kWh  ← solar generation peak
Hour 18 (6 PM):    370 gCO2/kWh  ← solar off, demand high
```
⚠️ This is synthetic data, NOT from a real grid. It is labeled FIXTURE throughout.

**Option B (optional)**: Real data from ElectricityMaps API (requires API key in `.env`)

---

## 5. The Cost Signal Explained

The cost signal represents "how expensive is it to run one Pod replica right now?"

For this student project, it is a **simulated sinusoidal curve** (like a cosine wave over 24 hours):

```python
# Peak cost at 2 PM UTC (heavy cloud demand), low at 3 AM
cost = BASE + AMPLITUDE * cos(2π × (hour - PEAK_HOUR) / 24)
# e.g.: 0.05 + 0.03 * cos(2π × (hour - 14) / 24) $/hour/replica
```

⚠️ This is NOT real cloud pricing. It is labeled **SIMULATED** everywhere.

---

## 6. How One Scaling Decision Is Made (End-to-End Trace)

**Scenario**: It's 14:00 UTC, high carbon (370 gCO2/kWh), high cost (0.09 $/hr/replica), and current load is 0.78 (above the 0.70 scale-up threshold).

**Step 1 — Observe**:
```
current_replicas = 2
current_load = 0.78  (from Prometheus CPU/request rate)
```

**Step 2 — Forecast**:
```
Forecasting service returns predicted_load = 0.82 (slightly up)
```

**Step 3 — Signals**:
```
carbon = 370 gCO2/kWh  (above threshold of 200 → carbon_above = True)
cost   = 0.09 $/hr     (above threshold of 0.08 → cost_above = True)
```

**Step 4 — Policy evaluation (policy.py)**:
```python
# Is it urgent? (>= 0.90)?
0.78 < 0.90 → NO, not urgent

# Is load above scale-up threshold?
max(0.78, 0.82) = 0.82 >= 0.70 → YES

# Are both carbon AND cost above thresholds?
carbon_above AND cost_above → YES → check deferral

# Is this deferral new?
last_deferral_time is None → yes, start a new deferral
0s < 300s max_deferral → DEFER

Action: DEFER
Reason: "DEFER: load 82% above scale-up threshold but
         carbon (370.0 gCO2/kWh > 200) AND cost ($0.0900/hr > $0.0800/hr)
         both elevated. Deferral age: 0s (max: 300s)."
```

**Step 5 — Act**: No replica change (DEFER action)

**Step 6 — Log**:
```json
{
  "event": "scaling_decision",
  "action": "defer",
  "current_replicas": 2,
  "desired_replicas": 2,
  "current_load": 0.78,
  "forecast_load": 0.82,
  "carbon_gco2_kwh": 370.0,
  "cost_usd_per_hr_simulated": 0.09,
  "reason": "DEFER: ..."
}
```

**Five minutes later**: If load is still 0.82 and deferral age > 300s → SCALE_UP (safety override).

**If load jumps to 0.95** (urgent): → URGENT_SCALE_UP immediately, deferral ignored.

---

## 7. Why Urgent Scaling Can Never Be Deferred

This is the most important safety property. Consider:
- Carbon is high, cost is high → deferral is active
- Load suddenly jumps to 0.95 (urgent_threshold)
- Users are experiencing slow responses or errors

The policy checks urgency FIRST (before checking carbon/cost). If load >= urgent_threshold:
```
→ URGENT_SCALE_UP immediately
→ carbon and cost preferences IGNORED
```

This is non-negotiable. Carbon savings that cause user-facing outages are unacceptable.

---

## 8. The HPA Baseline Explained

The Horizontal Pod Autoscaler in `autoscaler-baseline` namespace is configured with:
```yaml
averageUtilization: 70  # Scale when CPU > 70% of requested limit (100m)
```

It checks CPU every ~15 seconds and scales based on:
```
desired_replicas = ceil(current_replicas × current_cpu_util / target_util)
```

The HPA does NOT consider forecast, carbon, or cost. It is the "control group" in our experiment.

---

## 9. How to Trace a Decision Yourself

```bash
# Watch controller logs in real-time
kubectl logs -n autoscaler deployment/carbon-controller -f | python3 -c "
import sys, json
for line in sys.stdin:
    try: print(json.dumps(json.loads(line), indent=2))
    except: print(line, end='')
"

# Or get just the action and reason
kubectl logs -n autoscaler deployment/carbon-controller --tail=50 | \
  grep -o '"action": "[^"]*"' && grep -o '"reason": "[^"]*"'
```

Each log line is a complete decision record showing every input and the exact reason.

---

## 10. How Forecast Accuracy Is Measured

After a load test run, you can evaluate forecast accuracy:

```python
from forecaster import forecast, compute_accuracy

# Example: 20 observed values
observations = [10, 12, 11, 14, 16, 18, 17, 19, 20, 21,
                22, 20, 19, 18, 17, 16, 14, 12, 11, 10]

# Get SES forecast with evaluation (holds out last 20%)
result = forecast(observations, horizon_steps=1, evaluate=True)
print(f"MAE:  {result.mae:.3f}")   # Average absolute error
print(f"RMSE: {result.rmse:.3f}")  # Root mean squared error

# Lower is better; typical good forecast: MAE < 20% of mean value
```

**MAE** (Mean Absolute Error): Average distance between predictions and actuals.
**RMSE** (Root Mean Squared Error): Like MAE but penalizes large errors more. RMSE >= MAE always.

---

## 11. Glossary Quick Reference

| Term | One-line definition |
|---|---|
| Pod | One running container (or group of containers) in Kubernetes |
| Replica | One running copy of the workload |
| Deployment | Kubernetes resource that maintains a target number of replicas |
| HPA | Built-in Kubernetes Horizontal Pod Autoscaler (CPU-based by default) |
| Controller | Custom program implementing a reconciliation loop |
| Reconciliation | Compare actual state to desired state; take action to close the gap |
| Prometheus | Time-series database that scrapes /metrics endpoints |
| PromQL | Prometheus query language for computing rates, aggregations, etc. |
| gCO2eq/kWh | Grams of CO₂-equivalent per kilowatt-hour (carbon intensity unit) |
| p95 latency | The latency value below which 95% of requests complete |
| MAE | Mean Absolute Error — average prediction error |
| RMSE | Root Mean Squared Error — error measure penalizing large errors more |
| SES | Simple Exponential Smoothing — short-horizon time-series forecast |
| Cooldown | Minimum wait time between scaling actions (prevents flapping) |
| Deferral | Temporary delay of a non-urgent scaling action due to high signals |
