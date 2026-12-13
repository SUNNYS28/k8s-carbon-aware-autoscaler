# Cost/Carbon-Aware Kubernetes Autoscaler

> **Student portfolio project** — a custom Kubernetes controller that scales workloads considering electricity carbon intensity and simulated cost signals, compared against a standard HPA baseline.

---

## Architecture

```
┌─────────────────────┐     ┌──────────────────────────┐
│  Sample Workload    │────▶│  Prometheus (monitoring)  │
│  FastAPI · port 8000│     └───────────┬──────────────┘
│  /metrics endpoint  │                 │ PromQL queries
└─────────────────────┘                 ▼
                              ┌───────────────────────┐
                              │  Forecasting Service   │
                              │  Exponential Smoothing │
                              │  GET /predict          │
                              └──────────┬────────────┘
                                         │
     ┌─────────────────┐                 │    ┌─────────────────────┐
     │ Carbon Signal   │─────────────────┼────│  Cost Signal        │
     │ ElectricityMaps │                 │    │  Simulated curve    │
     │ or fixture      │                 │    │  SIMULATED LABEL    │
     └─────────────────┘                 │    └─────────────────────┘
                                         ▼
                              ┌───────────────────────┐
                              │  Custom Controller    │
                              │  Reconcile loop 60s   │
                              │  Safety + cooldown    │
                              └──────────┬────────────┘
                                         ▼
                              ┌───────────────────────┐
                              │  Kubernetes API       │
                              │  Patch Deployment     │
                              └──────────┬────────────┘
                                         ▼
                              ┌───────────────────────┐
                              │  Grafana Dashboard    │
                              │  Comparison charts    │
                              └───────────────────────┘

  autoscaler namespace = custom controller manages
  autoscaler-baseline namespace = HPA manages (SEPARATE, no conflict)
```

---

## Technology Stack

| Component | Technology |
|---|---|
| Sample workload | Python FastAPI |
| Forecasting | Python + statsmodels SimpleExpSmoothing |
| Carbon signal | ElectricityMaps API (optional) / Deterministic fixture |
| Cost signal | Simulated sinusoidal curve (SIMULATED - not real) |
| Controller | Python + kubernetes client |
| Monitoring | Prometheus + Grafana (kube-prometheus-stack) |
| Cluster | k3d (local, no cloud account needed) |
| Load tests | k6 |
| Packaging | Docker + Kubernetes manifests |

---

## Prerequisites

- macOS or Linux (arm64 or amd64)
- Docker Desktop >= 24
- k3d >= 5.x
- kubectl >= 1.28
- Helm >= 3.x
- Python >= 3.11
- k6 (optional, for load tests)

---

## Quick Start

```bash
# 1. Enter project
cd "K8s autoscaler"

# 2. Set up cluster + Python environment
bash scripts/setup-cluster.sh

# 3. Build images + deploy everything
bash scripts/build-and-deploy.sh

# 4. Port-forward for access (run each in a separate terminal)
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80
kubectl port-forward -n monitoring svc/prometheus-operated 9090:9090
kubectl port-forward -n autoscaler svc/sample-workload 8000:8000
kubectl port-forward -n autoscaler svc/forecasting-service 8010:8001
kubectl port-forward -n autoscaler svc/carbon-cost-service 8020:8002

# 5. Verify everything is running
kubectl get pods -n autoscaler
kubectl get pods -n autoscaler-baseline
kubectl get hpa -n autoscaler-baseline
kubectl logs -n autoscaler deployment/carbon-controller --tail=30
```

---

## Demo Commands

```bash
# Run full demo script
bash scripts/run-demo.sh

# Run unit tests
source .venv/bin/activate
python -m pytest tests/ -v

# Run linting
ruff check .

# Run load test (requires k6 + port-forward on port 8000)
k6 run load-tests/steady-load.js
k6 run load-tests/spike-load.js

# Evaluate results (after load test, with Prometheus port-forwarded)
python scripts/evaluate.py --prometheus-url http://localhost:9090

# Dry-run evaluation (no cluster needed - generates labeled synthetic examples)
python scripts/evaluate.py --dry-run
```

---

## Service Endpoints (after port-forward)

| Service | URL |
|---|---|
| Sample workload | http://localhost:8000 |
| Sample workload health | http://localhost:8000/health |
| Sample workload metrics | http://localhost:8000/metrics |
| Forecasting service | http://localhost:8010 |
| Carbon/cost service | http://localhost:8020 |
| Carbon/cost signals | http://localhost:8020/signals |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 (admin/admin) |

---

## Key Results (see results/)

After running the evaluation:

- results/evaluation_results.csv -- side-by-side metrics
- results/evaluation_results.json -- full JSON data
- results/comparison_chart.png -- bar chart comparison

IMPORTANT LABELS:
- Carbon values = SYNTHETIC (fixture data, not real grid)
- Cost values = SIMULATED (not real cloud pricing)
- Replica and latency values = MEASURED from Prometheus (when cluster runs)

---

## Project Structure

```
K8s autoscaler/
├── sample-workload/          # FastAPI HTTP workload with Prometheus metrics
├── forecasting-service/      # Exponential smoothing forecast service
├── carbon-cost-service/      # Carbon intensity + simulated cost service
├── controller/               # Custom Kubernetes reconciliation controller
├── k8s-manifests/            # All Kubernetes YAML manifests
├── load-tests/               # k6 load test scripts
├── tests/                    # Pytest unit tests
├── scripts/                  # Setup, build, demo, evaluate, teardown
├── results/                  # Generated evaluation output
├── docs/                     # Detailed documentation
├── .env.example              # Configuration reference (no secrets)
└── pyproject.toml            # Python tooling config (ruff)
```

---

## Limitations

1. Student-scale controller - single Deployment, single namespace, no CRDs or leader election.
2. Carbon data - fixture only unless a real ElectricityMaps API key is configured. Never presents fixture as real.
3. Cost data - simulated sinusoidal curve. Not real cloud pricing.
4. Evaluation - requires a running cluster and completed load tests for real metrics.
5. Forecast accuracy - requires Prometheus history (>= 5 samples); falls back to mean otherwise.

---

## Documentation

- docs/PROJECT_OVERVIEW.md -- Problem, motivation, objectives
- docs/ARCHITECTURE.md -- Component design, data flow, diagrams
- docs/LEARNING_GUIDE.md -- How everything works, tutorial-style
- docs/SETUP_AND_RUN.md -- Step-by-step setup and verification
- docs/TESTING_AND_EVALUATION.md -- Test strategy and evaluation
- docs/TROUBLESHOOTING.md -- Common issues and fixes
- docs/GLOSSARY.md -- Plain-English term definitions
- docs/DECISIONS.md -- Design decision rationale
- docs/DEMO_SCRIPT.md -- 3-minute demonstration guide

---

## Teardown

```bash
bash scripts/teardown.sh
```
