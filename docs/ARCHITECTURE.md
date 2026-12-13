# Architecture: Cost/Carbon-Aware Kubernetes Autoscaler

![System Architecture](images/architecture-diagram.png)

## Component Overview

The system has six distinct components, each with a single responsibility:

| Component | Language | Port | Namespace | Purpose |
|---|---|---|---|---|
| Sample Workload | Python FastAPI | 8000 | autoscaler / autoscaler-baseline | Generates HTTP traffic and exposes metrics |
| Forecasting Service | Python FastAPI + statsmodels | 8001 | autoscaler | Predicts near-future workload using SES |
| Carbon/Cost Service | Python FastAPI | 8002 | autoscaler | Provides carbon intensity and simulated cost |
| Custom Controller | Python | 8080 (metrics) | autoscaler | Reconciliation loop that drives scaling |
| Prometheus | kube-prometheus-stack | 9090 | monitoring | Time-series metrics collection |
| Grafana | kube-prometheus-stack | 3000 | monitoring | Dashboards and visualization |

---

## Data Flow

```
[Traffic Generator / k6]
        │  HTTP requests
        ▼
[Sample Workload :8000]
        │  Prometheus /metrics
        ▼
[Prometheus :9090]─────────────────────────────────────────────────┐
        │                                                           │
        │  PromQL (recent rate/CPU history)                         │  PromQL (eval)
        ▼                                                           │
[Forecasting Service :8001]                                        │
  SimpleExpSmoothing                                               │
  /predict → predicted_value                                       │
        │                                                          │
        └──────────────────────────────────┐                       │
                                           │                       │
[Carbon/Cost Service :8002]               │                       │
  carbon_provider (fixture or live API)   │                       │
  cost_provider (simulated curve)         │                       │
  /signals → { carbon, cost }             │                       │
        │                                 │                       │
        └────────────┬────────────────────┘                       │
                     │                                             │
                     ▼                                             │
[Custom Controller]                                                │
  1. Read current replicas (k8s API)                              │
  2. Query load from Prometheus ─────────────────────────────────▶│
  3. Query forecast (/predict)                                    │
  4. Query signals (/signals)                                     │
  5. Evaluate policy (policy.py)                                  │
  6. Patch deployment if needed (k8s API)                         │
  7. Emit structured JSON logs                                    │
  8. Update Prometheus metrics on :8080                           │
        │
        │  kubectl patch
        ▼
[Kubernetes API]
        │
        ▼
[Deployment replicas updated]
```

---

## Namespace Separation (Critical Design)

```
cluster: carbon-autoscaler
├── monitoring/
│   ├── prometheus-operated     (collects from both namespaces)
│   └── monitoring-grafana
│
├── autoscaler/                 ← CUSTOM CONTROLLER manages this
│   ├── sample-workload         (the actual workload)
│   ├── forecasting-service
│   ├── carbon-cost-service
│   └── carbon-controller       ← drives sample-workload replicas
│
└── autoscaler-baseline/        ← HPA manages this
    └── sample-workload         (identical workload)
    └── sample-workload-hpa     (HPA resource, CPU-based)
```

**Why separate namespaces?** If both the HPA and the custom controller tried to set replicas on the same Deployment simultaneously, they would fight each other, causing rapid oscillation ("flapping"). Separate namespaces ensure clean, fair comparison.

---

## Control Loop (Reconciliation)

```
Every 60 seconds (configurable):

  ┌─────────────────────────────────┐
  │ 1. OBSERVE                      │
  │    current_replicas (k8s API)   │
  │    current_load (Prometheus)    │
  └─────────────┬───────────────────┘
                │
  ┌─────────────▼───────────────────┐
  │ 2. FORECAST                     │
  │    predicted_load (forecasting) │
  │    (fallback: current_load)     │
  └─────────────┬───────────────────┘
                │
  ┌─────────────▼───────────────────┐
  │ 3. SIGNALS                      │
  │    carbon_gco2_kwh (fixture)    │
  │    cost_usd_hr (simulated)      │
  └─────────────┬───────────────────┘
                │
  ┌─────────────▼───────────────────┐
  │ 4. DECIDE (policy.py)           │
  │                                 │
  │    Is load >= urgent_threshold? │
  │    → URGENT_SCALE_UP (always)   │
  │                                 │
  │    Is load >= scale_up_thresh?  │
  │    AND both carbon & cost high? │
  │    AND deferral < max_defer?    │
  │    → DEFER (wait)               │
  │                                 │
  │    Deferral expired?            │
  │    → SCALE_UP (safety override) │
  │                                 │
  │    Is load < scale_down_thresh? │
  │    → SCALE_DOWN                 │
  │                                 │
  │    Otherwise → NO_CHANGE        │
  └─────────────┬───────────────────┘
                │
  ┌─────────────▼───────────────────┐
  │ 5. ACT                          │
  │    Patch Deployment replicas    │
  │    (only if action != NO_CHANGE │
  │     COOLDOWN, or DEFER)         │
  └─────────────┬───────────────────┘
                │
  ┌─────────────▼───────────────────┐
  │ 6. LOG & METRICS                │
  │    Structured JSON log          │
  │    Prometheus counters/gauges   │
  └─────────────────────────────────┘
```

---

## Policy Decision Tree

```
                     ┌─────────────────────────────────┐
                     │ Cooldown active?                │
                     │ (time since last scale < 120s)  │
                     └──────────┬──────────────────────┘
                           Yes  │  No
                                │
              ┌─────────────────┼──────────────────────────┐
              │                 ▼                          │
              │       Is load >= urgent_threshold (90%)?   │
              │       OR forecast >= urgent_threshold?     │
              │                 │                          │
              │         Yes─────┘  No                      │
              │          │          │                      │
              │          ▼          ▼                      │
              │   URGENT_SCALE_UP  Is load >= scale_up(70%)?
              │   (override any    │                       │
              │    cooldown)       │ No → check scale-down │
              │                   │ Yes                    │
              │                   ▼                        │
              │           Both carbon AND cost             │
              │           above thresholds?               │
              │                   │                       │
              │           Yes─────┘   No                  │
              │            │           │                  │
              │            ▼           ▼                  │
              │      Deferral age   SCALE_UP              │
              │      < max_defer?                         │
              │            │                              │
              │      Yes───┘  No                          │
              │       │        │                          │
              │       ▼        ▼                          │
              │     DEFER   SCALE_UP (max defer reached) │
              │                                           │
              └───────── Is load < scale_down (30%)? ────┘
                                  │
                          Yes─────┘  No
                           │          │
                           ▼          ▼
                       SCALE_DOWN  NO_CHANGE
```

---

## Forecasting: Simple Exponential Smoothing (SES)

SES computes a weighted average of all past observations where recent observations receive higher weight:

```
F(t+1) = alpha * y(t) + (1-alpha) * F(t)

Where:
  alpha = smoothing factor (0.0 = ignore new data, 1.0 = use only latest)
  y(t)  = current observed value (request rate, CPU fraction)
  F(t)  = previous forecast
```

The alpha parameter is auto-optimized by statsmodels to minimize in-sample error.

**Fallback**: If fewer than 5 observations are available, the service returns the mean of available data with a warning.

---

## Carbon Signal Design

```
ELECTRICITY_MAPS_API_KEY set?
       │
  Yes──┘  No
   │       │
   ▼       ▼
Live API  Fixture (24h profile)
   │         │
   │   Stale check (>15min old)
   │         │
   └─────────┘
        │
   CarbonReading {
     value_gco2_kwh,
     source,      ← "electricity_maps_live" | "fixture" | "fixture_fallback"
     is_stale,
     warning,
   }
```

The fixture is a 24-hour synthetic profile. It is clearly labeled everywhere as FIXTURE/SYNTHETIC.

---

## Key Design Decisions

See [DECISIONS.md](DECISIONS.md) and [docs/adr/](adr/) for full rationale. Summary:

1. **Python for all services** — single language, fast iteration, matches student familiarity
2. **SES forecasting** — simple, interpretable, no training data needed beyond recent Prometheus history
3. **Separate namespaces** for HPA vs custom controller — avoids controller conflict
4. **Fixture-first carbon data** — project works offline; real API is opt-in
5. **Simulated cost curve** — no cloud billing required; prominently labeled
6. **60s reconcile loop** — fast enough to react, slow enough to avoid flapping without cooldown
7. **Safety-first policy** — urgent scaling overrides ALL deferrals; no workload left stranded
