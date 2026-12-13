# PROJECT_STATUS.md — Cost/Carbon-Aware Kubernetes Autoscaler

**Last updated**: 2026-10-25

---

## Current Status: FUNCTIONAL (Unit Tests + Dry-Run Verified)

---

## What Works

### Code (all tested locally)

| Component | Status | Notes |
|---|---|---|
| Sample workload (FastAPI) | WORKING | main.py + Dockerfile present |
| Forecasting service | WORKING | forecaster.py + serve.py; SES + fallbacks |
| Carbon/cost service | WORKING | carbon_provider.py + cost_provider.py; fixture mode |
| Custom controller | WORKING | main.py + policy.py; full reconcile loop |
| Unit tests | PASSING (60/60) | All tests pass after fixing f-string bugs in policy.py |
| Ruff linting | CLEAN | 0 errors after auto-fix run |
| Dry-run evaluation | WORKING | evaluate.py --dry-run generates CSV, JSON, PNG chart |

### Infrastructure

| Component | Status | Notes |
|---|---|---|
| k3d cluster `carbon-autoscaler` | RUNNING | 1 server + 2 agents |
| kube-prometheus-stack | RUNNING | Prometheus + Grafana in monitoring namespace |
| autoscaler namespace | EXISTS | Empty (no pods yet until build completes) |
| autoscaler-baseline namespace | EXISTS | Empty (no pods yet) |

### Documentation

| Document | Status |
|---|---|
| README.md | COMPLETE |
| PROJECT_PLAN.md | COMPLETE |
| PROJECT_STATUS.md | THIS FILE |
| docs/PROJECT_OVERVIEW.md | COMPLETE |
| docs/ARCHITECTURE.md | COMPLETE |
| docs/LEARNING_GUIDE.md | COMPLETE |
| docs/SETUP_AND_RUN.md | COMPLETE |
| docs/TESTING_AND_EVALUATION.md | COMPLETE |
| docs/TROUBLESHOOTING.md | COMPLETE |
| docs/GLOSSARY.md | COMPLETE |
| docs/DECISIONS.md | COMPLETE |
| docs/DEMO_SCRIPT.md | COMPLETE |
| .env.example | COMPLETE |
| k8s-manifests/grafana-dashboards/ | PENDING |

---

## Commands Last Run (and results)

```bash
# Tests (60/60 pass)
python -m pytest tests/ -v
# Output: 60 passed, 6 warnings in 1.49s

# Linting (clean)
ruff check .
# Output: All checks passed!

# Dry-run evaluation
python scripts/evaluate.py --dry-run
# Output: Chart saved: results/comparison_chart.png
#         CSV written: results/evaluation_results.csv

# Cluster status
kubectl get pods -A  # Prometheus + Grafana running; autoscaler pods building
```

---

## Build and Deploy Status

**In progress**: `bash scripts/build-and-deploy.sh` is running.

Expected to deploy:
- `sample-workload:v2` → autoscaler + autoscaler-baseline
- `forecasting-service:v1` → autoscaler
- `carbon-cost-service:v1` → autoscaler
- `carbon-controller:v1` → autoscaler

---

## Known Issues / Bugs Fixed

1. **FIXED**: `policy.py` lines 220, 225 — invalid f-string format specifiers (`:.1f if x else 'N/A'` inside `{}` is invalid Python). Fixed by moving conditional outside the format spec.
   - Impact: 6 unit tests were failing; now all 60 pass.

2. **KNOWN**: `statsmodels` RuntimeWarning: `divide by zero encountered in log` when fitting SES on a constant series (all identical values). This is internal to statsmodels and is handled by the `except Exception` fallback that returns a mean-based result. Does not affect correctness.

3. **KNOWN**: Grafana dashboard JSON provisioning not yet complete. Dashboard must be created manually in Grafana UI or the JSON file needs to be added to `k8s-manifests/grafana-dashboards/`.

---

## Remaining Tasks

- [ ] Verify deployment completes successfully (`kubectl get pods -n autoscaler`)
- [ ] Verify HPA is active (`kubectl get hpa -n autoscaler-baseline`)
- [ ] Verify controller is making decisions (`kubectl logs -n autoscaler deployment/carbon-controller`)
- [ ] Create Grafana dashboard JSON and provision it
- [ ] Run actual load test against both namespaces
- [ ] Run evaluate.py against real Prometheus data (not dry-run)
- [ ] Update this file with measured evaluation results

---

## Next Steps for User

```bash
# 1. Wait for build-and-deploy.sh to complete

# 2. Port-forward services
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80 &
kubectl port-forward -n monitoring svc/prometheus-operated 9090:9090 &
kubectl port-forward -n autoscaler svc/sample-workload 8000:8000 &

# 3. Verify
kubectl get pods -n autoscaler
kubectl logs -n autoscaler deployment/carbon-controller --tail=30

# 4. Run load test
k6 run load-tests/steady-load.js

# 5. Evaluate
python scripts/evaluate.py --prometheus-url http://localhost:9090
```

---

## Blockers

None currently. All unit tests pass; code is clean; cluster is running.

The only unverified item is actual cluster execution (build may be in progress).
