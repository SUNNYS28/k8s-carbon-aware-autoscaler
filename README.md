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
| Carbon signal | ElectricityMaps API (optional) / Deterministic 24h fixture (`FIXTURE/SYNTHETIC`) |
| Cost signal | Simulated sinusoidal curve (`SIMULATED` — not real cloud pricing) |
| Controller | Python + `kubernetes` client (least-privilege RBAC) |
| Monitoring | Prometheus + Grafana (`kube-prometheus-stack`) |
| Cluster | `k3d` (local k3s in Docker, zero cloud cost) |
| Load tests | `k6` (`steady-load.js`, `spike-load.js`, `spike-arrival-rate.js`, `daily-cycle.js`) |
| Packaging & Quality | Multi-stage Dockerfiles, Kubernetes YAML, `pytest`, `ruff` |

---

## Prerequisites

- macOS or Linux (`arm64` or `amd64`)
- Docker Desktop >= 24
- `k3d` >= 5.x, `kubectl` >= 1.28, `helm` >= 3.x
- Python >= 3.11
- `k6` (local or in-cluster `grafana/k6` for Service-load-balanced tests)

---

## Quick Start

```bash
# 1. Enter project
cd k8s-carbon-aware-autoscaler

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
# Port-forward UIs & services (separate terminals)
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
python scripts/evaluate.py --prometheus-url http://localhost:9090 --duration-hours 0.1083

# Dry-run evaluation (no cluster needed — labeled synthetic example)
python scripts/evaluate.py --dry-run
```

---

## Measured Evaluation Results

### Headline Comparison: Equivalent Offered Traffic (`spike-arrival-rate.js`)

Using an open-loop `ramping-arrival-rate` schedule (`1 → 14 → 1 req/s`, `6.5 min`, `STRESS_MS=100`, identical probe timeouts) so both autoscalers receive the **exact same offered request rate**:

| Metric | Custom Controller (`autoscaler`) | HPA Baseline (`autoscaler-baseline`) | Diff | Data Type |
|---|---:|---:|---:|---|
| Completed Requests (`k6`) | `2,721` (`6.976 req/s`) | `2,729` (`6.989 req/s`) | `-0.3%` (`-0.2%` rate) | **MEASURED** |
| Avg Request Rate (Prometheus) | `8.085 req/s` | `8.228 req/s` | `-1.7%` | **MEASURED** |
| p95 Latency (Prometheus) | `0.9637 s` | `0.2452 s` | `+293.0%` | **MEASURED** |
| p95 Latency (`k6` client-side) | `2.1900 s` | `0.3823 s` | `+472.9%` | **MEASURED** |
| Error Rate | `0.00%` (`0.0000 req/s`) | `0.00%` (`0.0000 req/s`) | — | **MEASURED** |
| Avg Replicas (Prometheus) | `4.00` | `4.33` | `-7.6%` | **MEASURED** |
| Pod-Hours | `0.4332` | `0.4689` | `-7.6%` | **ESTIMATED** |
| Estimated Carbon (`427.56 gCO2/kWh`, `10W`) | `1.85 gCO2` | `2.00 gCO2` | `-7.5%` (`-7.6%` unrounded) | **SYNTHETIC / ESTIMATED** |
| Estimated Cost (`$0.07680/hr/replica`) | `$0.03327` | `$0.03602` | `-7.6%` | **SIMULATED / ESTIMATED** |

![Evaluation Comparison Chart](docs/images/comparison_chart.png)

> **Key Trade-off & Methodology Notes**: Under equivalent open-loop traffic (`2,721` vs `2,729` requests, `0%` errors), the custom controller exercised `defer: 1`, `urgent_scale_up: 2`, `cooldown: 1`, and `no_change: 12`, using **`7.6%` fewer pod-hours** (and lower synthetic carbon / simulated cost), while HPA reacted sooner during the ramp (`15s` sync vs `60s` reconcile loop) for lower transient p95 latency (`0.2452 s` vs `0.9637 s` Prometheus; `0.3823 s` vs `2.1900 s` `k6`). Prometheus `avg_request_rate_rps` (`~8.1–8.2 req/s`) exceeds `k6` average rate (`~6.98 req/s`) because `evaluate.py` rounds `0.1083 h` (`6.5 min`) to a `6m` subquery window shifted by a `20s` post-test scrape wait. Additional closed-loop suites (`steady-load.js`, `daily-cycle.js`, and archived `spike-load.js`) and full rounding/methodology notes are documented in [docs/TESTING_AND_EVALUATION.md](docs/TESTING_AND_EVALUATION.md) and `results/`.

---

## Project Structure

```
K8s autoscaler/
├── sample-workload/          # FastAPI HTTP workload with Prometheus metrics
├── forecasting-service/      # SES workload forecast service + PromQL client
├── carbon-cost-service/      # Carbon intensity (fixture/live) + simulated cost API
├── controller/               # Custom Kubernetes reconciliation controller + policy
├── k8s-manifests/            # Namespaces, RBAC, Deployments, HPA, ServiceMonitors, Grafana JSON
├── load-tests/               # k6 steady-load.js, spike-load.js, spike-arrival-rate.js, daily-cycle.js
├── tests/                    # Pytest unit tests (63 tests)
├── scripts/                  # setup-cluster.sh, build-and-deploy.sh, evaluate.py, run-demo.sh, teardown.sh
├── results/                  # Measured evaluation CSV/JSON/PNG outputs + results/archive/
├── docs/                     # Architecture, ADRs, learning guide, setup, testing, demo, viva Q&A
├── HANDOVER_REPORT.md        # Model continuation handover checkpoint report
├── PROJECT_PLAN.md           # Project phases and acceptance criteria
├── PROJECT_STATUS.md         # Final verified status & measured results
└── .env.example              # Configuration reference (no secrets)
```

---

## Documentation

- [HANDOVER_REPORT.md](HANDOVER_REPORT.md) — Recovered state and continuation audit
- [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md) — Problem statement, motivation, and scope
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Component design, data flow, and policy tree
- [docs/LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md) — Beginner-friendly walkthrough for students
- [docs/SETUP_AND_RUN.md](docs/SETUP_AND_RUN.md) — Step-by-step installation and execution guide
- [docs/TESTING_AND_EVALUATION.md](docs/TESTING_AND_EVALUATION.md) — Full test strategy, methodology audit, and all measured results
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) — Common errors and fixes
- [docs/GLOSSARY.md](docs/GLOSSARY.md) — Plain-English technical glossary
- [docs/DECISIONS.md](docs/DECISIONS.md) & [docs/adr/](docs/adr/) — Architecture Decision Records
- [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) — Complete live demonstration guide (commands, expected outputs, Grafana, architecture)
- [docs/VIVA_AND_INTERVIEW_QA.md](docs/VIVA_AND_INTERVIEW_QA.md) — Academic viva & SRE interview Q&A

---

## Limitations

1. **Student-scale controller**: Manages a single Deployment in a single namespace; no CRDs or leader election.
2. **Fixture carbon data**: Uses the deterministic 24h fixture (`280–480 gCO2eq/kWh`, mean `381.25`) unless `ELECTRICITY_MAPS_API_KEY` is supplied.
3. **Simulated cost**: Sinusoidal cost curve (`$0.03–$0.08/hr/replica`, mean `$0.055/hr`), not real cloud provider billing.
4. **Linear power model**: Carbon calculations assume a fixed `10 W` per replica (`WATTS_PER_REPLICA`), ignoring host idle power and dynamic CPU power curves.

---

## Teardown

```bash
bash scripts/teardown.sh          # remove autoscaler & autoscaler-baseline namespaces
bash scripts/teardown.sh --full   # also delete the k3d cluster
```
