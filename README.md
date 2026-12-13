# Cost/Carbon-Aware Kubernetes Autoscaler

> **B.Tech ICT / SRE Portfolio Project** — a custom Kubernetes controller that makes scaling decisions using workload demand forecasting, electricity grid carbon intensity, and simulated compute cost, evaluated against Kubernetes' built-in CPU-based Horizontal Pod Autoscaler (HPA).

---

## Architecture

![System Architecture](docs/images/architecture-diagram.png)

* **Namespace `autoscaler`**: Managed by `carbon-controller` (60s reconciliation loop querying `forecasting-service` and `carbon-cost-service`).
* **Namespace `autoscaler-baseline`**: Managed by Kubernetes `HorizontalPodAutoscaler` (`autoscaling/v2`, 70% CPU target).
* **Namespace `monitoring`**: `kube-prometheus-stack` (Prometheus + provisioned Grafana dashboard).

---

## Technology Stack

| Component | Technology |
|---|---|
| Sample workload | Python FastAPI + `prometheus_client` |
| Forecasting | Python + `statsmodels` Simple Exponential Smoothing (`SES`) |
| Carbon signal | ElectricityMaps API (optional) / Deterministic 24h fixture (`SYNTHETIC`) |
| Cost signal | Simulated sinusoidal curve (`SIMULATED` — not real cloud pricing) |
| Controller | Python + `kubernetes` client (least-privilege RBAC) |
| Monitoring | Prometheus + Grafana (`kube-prometheus-stack`) |
| Cluster | `k3d` (local k3s in Docker, zero cloud cost) |
| Load tests | `k6` (`steady-load.js`, `spike-load.js`, `daily-cycle.js`) |
| Packaging & Quality | Multi-stage Dockerfiles, Kubernetes YAML, `pytest`, `ruff` |

---

## Prerequisites

- macOS or Linux (`arm64` or `amd64`)
- Docker Desktop >= 24
- `k3d` >= 5.x, `kubectl` >= 1.28, `helm` >= 3.x
- Python >= 3.11
- `k6` (optional locally; evaluation also supports in-cluster `grafana/k6`)

---

## Quick Start

```bash
# 1. Enter project
cd "K8s autoscaler"

# 2. Set up cluster + monitoring + Python virtualenv (idempotent)
bash scripts/setup-cluster.sh

# 3. Build native images, import into k3d, provision Grafana dashboard, and deploy
bash scripts/build-and-deploy.sh

# 4. Verify deployments
kubectl get pods -n autoscaler
kubectl get pods -n autoscaler-baseline
kubectl get hpa -n autoscaler-baseline
kubectl logs -n autoscaler deployment/carbon-controller --tail=20
```

---

## Port-Forward & Demo Commands

```bash
# Port-forward services (separate terminals)
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80
kubectl port-forward -n monitoring svc/prometheus-operated 9090:9090
kubectl port-forward -n autoscaler svc/sample-workload 8000:8000
kubectl port-forward -n autoscaler svc/forecasting-service 8010:8001
kubectl port-forward -n autoscaler svc/carbon-cost-service 8020:8002

# Retrieve Grafana admin password (if kube-prometheus-stack generated one)
kubectl get secret -n monitoring monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d; echo

# Run unit tests (63 tests) and linter
source .venv/bin/activate
python -m pytest tests/ -v
ruff check .

# Evaluate against live Prometheus
python scripts/evaluate.py --prometheus-url http://localhost:9090 --duration-hours 0.12

# Dry-run evaluation (no cluster needed — labeled synthetic example)
python scripts/evaluate.py --dry-run
```

---

## Measured Evaluation Results (`spike-load.js`)

Sequential 7-minute identical `k6` spike tests (`0 → 5 → 40 → 5 → 0` VUs) run in-cluster against `autoscaler-baseline` (HPA) and `autoscaler` (custom controller) on `2026-12-13`:

| Metric | Custom Controller (`autoscaler`) | HPA Baseline (`autoscaler-baseline`) | Diff | Source |
|---|---:|---:|---:|---|
| Avg Request Rate (Prometheus) | `13.027 req/s` | `8.006 req/s` | `+62.7%` | **MEASURED** |
| p95 Latency (Prometheus) | `2.2930 s` | `2.3318 s` | `-1.7%` | **MEASURED** |
| k6 Client Throughput | `12.47 req/s` (5,241 reqs) | `9.01 req/s` (3,786 reqs) | `+38.4%` | **MEASURED** |
| k6 Client p95 Latency | `2.41 s` (max `3.14 s`) | `4.95 s` (max `11.87 s`) | `-51.3%` | **MEASURED** |
| k6 Failed Requests | `0.00%` (0/5,241) | `0.18%` (7/3,786) | — | **MEASURED** |
| Avg Replicas (Prometheus) | `4.57` | `4.14` | `+10.4%` | **MEASURED** |
| Pod-Hours | `0.5484` | `0.4968` | `+10.4%` | **ESTIMATED** |
| Carbon [SYNTHETIC] | `1.65 gCO2` | `1.49 gCO2` | `+10.7%` | **SYNTHETIC** |
| Cost [SIMULATED] | `$0.0274` | `$0.0248` | `+10.4%` | **SIMULATED** |

![Evaluation Comparison Chart](docs/images/comparison_chart.png)

> **Key takeaway (Safety-First Trade-off)**: During the spike test, carbon (`~470 gCO2/kWh`) and simulated cost (`~$0.072/hr`) were both elevated, yet `carbon-controller` immediately scaled `1 → 4 → 5` replicas via `URGENT_SCALE_UP` (never delaying urgent capacity). It consumed `+10.4%` more pod-hours than HPA, eliminating request failures (`0.00%` vs `0.18%`) and Pod restarts (`0` vs `2`) while serving `+62.7%` more server-side throughput. Separately, under moderate load (`73%–79%` CPU), live controller logs confirmed `action: "defer"` when scaling was non-urgent.

See `results/evaluation_results.csv`, `results/evaluation_results.json`, and [docs/TESTING_AND_EVALUATION.md](docs/TESTING_AND_EVALUATION.md).

---

## Project Structure

```
K8s autoscaler/
├── sample-workload/          # FastAPI HTTP workload with Prometheus metrics
├── forecasting-service/      # SES workload forecast service + PromQL client
├── carbon-cost-service/      # Carbon intensity (fixture/live) + simulated cost API
├── controller/               # Custom Kubernetes reconciliation controller + policy
├── k8s-manifests/            # Namespaces, RBAC, Deployments, HPA, ServiceMonitors, Grafana JSON
├── load-tests/               # k6 steady-load.js, spike-load.js, daily-cycle.js
├── tests/                    # Pytest unit tests (63 tests)
├── scripts/                  # setup-cluster.sh, build-and-deploy.sh, evaluate.py, run-demo.sh, teardown.sh
├── results/                  # Measured evaluation outputs & comparison chart
├── docs/                     # Architecture, ADRs, learning guide, setup, testing, viva Q&A
├── HANDOVER_REPORT.md        # Model continuation handover checkpoint report
├── PROJECT_PLAN.md           # Project phases and acceptance criteria
├── PROJECT_STATUS.md         # Live checkpoint status & verified results
└── .env.example              # Configuration reference (no secrets)
```

---

## Documentation

- [HANDOVER_REPORT.md](HANDOVER_REPORT.md) — Recovered state and continuation audit
- [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md) — Problem statement, motivation, and scope
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Component design, data flow, and policy tree
- [docs/LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md) — Beginner-friendly walkthrough for students
- [docs/SETUP_AND_RUN.md](docs/SETUP_AND_RUN.md) — Step-by-step installation and execution guide
- [docs/TESTING_AND_EVALUATION.md](docs/TESTING_AND_EVALUATION.md) — Test strategy and measured evaluation report
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) — Common errors and fixes
- [docs/GLOSSARY.md](docs/GLOSSARY.md) — Plain-English technical glossary
- [docs/DECISIONS.md](docs/DECISIONS.md) & [docs/adr/](docs/adr/) — Architecture Decision Records
- [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) — 3–5 minute live demonstration script
- [docs/VIVA_AND_INTERVIEW_QA.md](docs/VIVA_AND_INTERVIEW_QA.md) — Viva voce & SRE interview Q&A

---

## Limitations

1. **Student-scale controller**: Manages a single Deployment in a single namespace; no CRDs or leader election.
2. **Synthetic carbon data**: Uses the 24h fixture (`FIXTURE`) unless `ELECTRICITY_MAPS_API_KEY` is supplied.
3. **Simulated cost**: Sinusoidal cost curve (`SIMULATED`), not real cloud provider billing.
4. **Fixed power assumption**: Carbon estimate assumes `10 W` per replica (`WATTS_PER_REPLICA`).

---

## Teardown

```bash
bash scripts/teardown.sh          # remove autoscaler & autoscaler-baseline namespaces
bash scripts/teardown.sh --full   # also delete the k3d cluster
```
