# PROJECT_PLAN.md — Cost/Carbon-Aware Kubernetes Autoscaler

## Environment Summary (verified)

| Item | Value |
|---|---|
| OS | macOS arm64 (Apple Silicon) |
| Python | 3.14.7 (`.venv` virtualenv) |
| Docker | 29.7.2 |
| kubectl | v1.36.3 |
| k3d | v5.9.0 |
| k3s (cluster) | v1.35.5+k3s1 (`linux/arm64` nodes) |
| helm | v4.2.3 |
| k6 | v2.1.0 (local) + `grafana/k6` v2.4.0 (in-cluster) |
| Cluster | `carbon-autoscaler` (1 server + 2 agents) |
| Monitoring | `kube-prometheus-stack` in `monitoring` namespace |

---

## Architecture (Implemented & Verified)

```
┌─────────────────────┐     ┌─────────────────────────┐
│  Sample Workload     │────▶│  Prometheus (monitoring) │
│  FastAPI + metrics   │     └───────────┬─────────────┘
│  port 8000           │                 │ PromQL queries
└─────────────────────┘                 ▼
                              ┌───────────────────────┐
                              │  Forecasting Service   │
                              │  Exponential smoothing  │
                              │  POST /predict          │
                              └──────────┬─────────────┘
                                         │
     ┌─────────────────┐                │    ┌─────────────────────┐
     │ Carbon Signal    │────────────────┼────│  Cost Signal        │
     │ ElectricityMaps  │                │    │  Simulated curve    │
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
- [x] Git checkpoint (`806f9a2`, handover checkpoint `94a8ecd`)
- [x] Create `PROJECT_PLAN.md`
- [x] Create `PROJECT_STATUS.md`

### Phase 1 — Project Scaffold & Python Environment ✅
- [x] Create full directory structure
- [x] Create Python virtualenv + requirements files
- [x] Write `.gitignore` and `.env.example`

### Phase 2 — Sample Workload ✅
- [x] FastAPI service with request metrics (`http_requests_total`, `http_request_duration_seconds`, `http_errors_total`, `cpu_pressure_ratio`)
- [x] `/health`, `/ready`, `/metrics` endpoints
- [x] `/stress` and `/pi` CPU-stress endpoints for load testing
- [x] Dockerfile + `linux/arm64` build + `k3d image import`
- [x] Deploy to `autoscaler` namespace
- [x] Verify metrics scraped by Prometheus (`up`)

### Phase 3 — Forecasting Service ✅
- [x] Simple Exponential Smoothing forecaster (`statsmodels==0.14.4` + `pandas<3.0`)
- [x] FastAPI `/predict` and `/accuracy` endpoints
- [x] Fallback for insufficient history (`mean_fallback`, `zero_fallback`) & Prometheus outage
- [x] Tests + MAE/RMSE reporting
- [x] Dockerfile + k3d deploy & live `/predict` verification

### Phase 4 — Carbon & Cost Signal Service ✅
- [x] Carbon provider interface (`get_carbon_intensity`)
- [x] Local 24h fixture (offline/default mode)
- [x] ElectricityMaps live client (API key optional)
- [x] Simulated cost curve (`SIMULATED` label)
- [x] Tests + FastAPI endpoints (`/carbon`, `/cost`, `/signals`, profiles)
- [x] Dockerfile + k3d deploy & live `/signals` verification

### Phase 5 — Custom Controller ✅
- [x] Reconciliation loop (60s interval) + normalized forecast parsing
- [x] Decision policy: urgent, deferred, cooldown, scale-down
- [x] Structured JSON logs + Prometheus metrics (`:8080/metrics`)
- [x] RBAC least privilege (`Role` + `RoleBinding` in `autoscaler`)
- [x] Failure fallbacks (verified live when forecasting unavailable)
- [x] Tests for policy, normalization, and fallbacks
- [x] Dockerfile + k3d deploy & live scaling verification (`URGENT_SCALE_UP` + `DEFER` + `SCALE_DOWN`)

### Phase 6 — Baseline HPA ✅
- [x] `autoscaler-baseline` namespace + identical workload
- [x] HPA (`autoscaling/v2`) on baseline (CPU 70% target, 1–5 replicas)
- [x] Verify HPA scaling under load (`1 → 5` replicas)

### Phase 7 — Observability & Grafana ✅
- [x] ServiceMonitors for all 5 targets in `monitoring`
- [x] Grafana dashboard JSON provisioned via ConfigMap (`grafana_dashboard=1`) and verified via Grafana API

### Phase 8 — Load Tests & Evaluation ✅
- [x] k6 `steady-load.js`, `spike-load.js`, and `daily-cycle.js` scripts
- [x] Live Prometheus evaluation script + CSV + JSON + PNG comparison charts (`results/`)

### Phase 9 — Documentation ✅
- [x] `README.md`, `HANDOVER_REPORT.md`, `PROJECT_STATUS.md`, and all `docs/` files + `docs/adr/` + `docs/images/` + `VIVA_AND_INTERVIEW_QA.md`
- [x] Final lint (`ruff check .`) + test run (`pytest tests/ -v`)
- [x] `PROJECT_STATUS.md` updated with measured results

---

## Acceptance Criteria

| Criterion | Status | How verified |
|---|---|---|
| Sample workload serves HTTP + metrics | ✅ VERIFIED | `curl /health` and Prometheus `http_requests_total` scraping `up` |
| Prometheus scrapes all targets | ✅ VERIFIED | `/api/v1/targets` shows all 5 targets `up` |
| Forecast service returns prediction | ✅ VERIFIED | `POST /predict` returned `method="ses", data_source="prometheus"` |
| Carbon/cost service returns data (fixture) | ✅ VERIFIED | `GET /signals` returned `fixture` + `simulated_curve` without API key |
| Custom controller scales replicas | ✅ VERIFIED | `URGENT_SCALE_UP` scaled `1 → 4 → 5` in `autoscaler` |
| Non-urgent deferral works | ✅ VERIFIED | Moderate load (`73%–79%`) logged `action="defer"` when carbon & cost high |
| Cooldown prevents flapping | ✅ VERIFIED | Controller logs show `COOLDOWN` active (`59s–60s remaining`) |
| Urgent scale-up not deferred | ✅ VERIFIED | Spike load scaled `1 → 4 → 5` despite `carbon=470` and `cost=$0.072/hr` |
| HPA scales independently | ✅ VERIFIED | `sample-workload-hpa` scaled `1 → 5` (`cpu: 141%/70%`) |
| Grafana dashboard loads | ✅ VERIFIED | Grafana API `/api/dashboards/uid/carbon-autoscaler-v1` returned 14 panels |
| Unit tests pass | ✅ VERIFIED | `pytest tests/ -v`: `63 passed` |
| Linting passes | ✅ VERIFIED | `ruff check .`: `All checks passed!` |
| Evaluation produces real charts | ✅ VERIFIED | `results/comparison_chart.png`, `.csv`, `.json` generated from Prometheus |

---

## Key Design Decisions

1. Python for all services (fast iteration, single language)
2. k3d cluster reuse with native `linux/arm64` builds; separate `autoscaler` / `autoscaler-baseline` namespaces
3. Simple Exponential Smoothing forecaster (`statsmodels`) with RPS normalization in controller
4. Local deterministic fixture for carbon (real ElectricityMaps API optional)
5. Simulated sinusoidal cost curve (prominently labeled `SIMULATED`)
6. Namespace isolation: `autoscaler` vs `autoscaler-baseline` (zero controller conflict)
7. Sequential identical in-cluster `k6` evaluation for fair comparison without `port-forward` pinning
