# PROJECT_PLAN.md — Cost/Carbon-Aware Kubernetes Autoscaler

## Environment Summary (discovered at project start)

| Item | Value |
|---|---|
| OS | macOS 15.6.1 arm64 |
| Python | 3.14.7 (packages installed in venv) |
| Docker | 29.7.2 |
| kubectl | v1.36.3 |
| k3d | v5.9.0 |
| k3s (cluster) | v1.35.5+k3s1 |
| helm | v4.2.3 |
| k6 | v2.1.0 |
| Cluster | `carbon-autoscaler` (1 server + 2 agents) already running |
| Monitoring | kube-prometheus-stack already deployed in `monitoring` namespace |
| Sample workload | `sample-workload:v1` already deployed in `default` namespace |

---

## Architecture (Target)

```
┌─────────────────────┐     ┌─────────────────────────┐
│  Sample Workload     │────▶│  Prometheus (monitoring) │
│  FastAPI + metrics   │     └───────────┬─────────────┘
│  port 8000           │                 │ PromQL queries
└─────────────────────┘                 ▼
                              ┌───────────────────────┐
                              │  Forecasting Service   │
                              │  Exponential smoothing  │
                              │  GET /predict           │
                              └──────────┬─────────────┘
                                         │
     ┌─────────────────┐                │    ┌─────────────────────┐
     │ Carbon Signal    │────────────────┼────│  Cost Signal        │
     │ Electricity Maps │                │    │  Simulated curve    │
     │ or local fixture │                │    │  (SIMULATED label)  │
     └─────────────────┘                │    └─────────────────────┘
                                         ▼
                              ┌───────────────────────┐
                              │  Custom Controller     │
                              │  Reconcile loop (60s)  │
                              │  Safety + cooldown     │
                              └──────────┬─────────────┘
                                         ▼
                              ┌───────────────────────┐
                              │  Kubernetes API        │
                              │  Scale Deployments     │
                              └──────────┬─────────────┘
                                         ▼
                              ┌───────────────────────┐
                              │  Grafana Dashboard     │
                              │  Comparison charts     │
                              └───────────────────────┘
```

---

## Phases and Milestones

### Phase 0 — Foundation & Planning ✅
- [x] Read guide files
- [x] Inspect environment (OS, tools, cluster state)
- [x] Git checkpoint
- [x] Create PROJECT_PLAN.md
- [x] Create PROJECT_STATUS.md

### Phase 1 — Project Scaffold & Python Environment
- [ ] Create full directory structure
- [ ] Create Python virtualenv + requirements files
- [ ] Write .gitignore and .env.example

### Phase 2 — Sample Workload
- [ ] FastAPI service with request metrics
- [ ] /health, /ready, /metrics endpoints
- [ ] CPU-stress endpoint for load testing
- [ ] Dockerfile + build + k3d import
- [ ] Deploy to autoscaler namespace
- [ ] Verify metrics scraped by Prometheus

### Phase 3 — Forecasting Service
- [ ] Exponential smoothing forecaster
- [ ] FastAPI /predict endpoint
- [ ] Fallback for insufficient history
- [ ] Tests + MAE/RMSE reporting
- [ ] Dockerfile + k3d deploy

### Phase 4 — Carbon & Cost Signal Service
- [ ] CarbonSignalProvider interface
- [ ] Local fixture (offline/default mode)
- [ ] ElectricityMaps live client (API key optional)
- [ ] Simulated cost curve (SIMULATED label)
- [ ] Tests + FastAPI endpoints
- [ ] Dockerfile + k3d deploy

### Phase 5 — Custom Controller
- [ ] Reconciliation loop (60s interval)
- [ ] Decision policy: urgent, deferred, cooldown
- [ ] Structured JSON logs + Prometheus metrics
- [ ] RBAC least privilege
- [ ] Failure fallbacks
- [ ] Tests for policy and fallbacks
- [ ] Dockerfile + k3d deploy

### Phase 6 — Baseline HPA
- [ ] autoscaler-baseline namespace + workload
- [ ] HPA on baseline (CPU-based)
- [ ] Verify HPA scaling

### Phase 7 — Observability & Grafana
- [ ] ServiceMonitors for all services
- [ ] Grafana dashboard JSON (provisioned)

### Phase 8 — Load Tests & Evaluation
- [ ] k6 steady / spike / daily-cycle scripts
- [ ] Evaluation script + CSV + charts

### Phase 9 — Documentation
- [ ] README.md + all docs/ files
- [ ] Final lint + test run
- [ ] PROJECT_STATUS.md update

---

## Acceptance Criteria

| Criterion | How verified |
|---|---|
| Sample workload serves HTTP + metrics | curl localhost:PORT/metrics after port-forward |
| Prometheus scrapes metrics | PromQL http_requests_total returns data |
| Forecast service returns prediction | curl /predict with sample payload |
| Carbon/cost service returns data (fixture) | curl /carbon /cost without API key |
| Custom controller scales replicas | kubectl get pods -n autoscaler changes |
| Cooldown prevents flapping | Controller logs show cooldown active |
| Urgent scale-up not deferred | Test: high-load+high-carbon still scales |
| HPA scales independently | kubectl get hpa -n autoscaler-baseline |
| Grafana dashboard loads | Browser at grafana port-forward |
| Unit tests pass | pytest tests/ exits 0 |
| Linting passes | ruff check . exits 0 |
| Evaluation produces charts | results/comparison_chart.png exists |

---

## Key Design Decisions

1. Python for all services (fast iteration, single language)
2. k3d cluster reuse; new namespaces added
3. Exponential smoothing forecaster (interpretable, lightweight)
4. Local fixture for carbon (deterministic; real API optional)
5. Simulated cost curve (sinusoidal, prominently labeled SIMULATED)
6. Separate namespaces: autoscaler vs autoscaler-baseline (no controller conflict)
7. Sequential evaluation with same k6 scripts for fair comparison
