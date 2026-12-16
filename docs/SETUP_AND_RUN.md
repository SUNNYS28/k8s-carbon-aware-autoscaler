# Setup and Run Guide

This guide provides exact, copy-pasteable commands for setting up, deploying, verifying, and tearing down the project in a fresh local environment.

## Prerequisites

Verify these tools are installed before starting:

```bash
docker --version    # >= 24.x
k3d version         # >= 5.x
kubectl version --client  # >= 1.28
helm version        # >= 3.x
python3 --version   # >= 3.11
k6 version          # optional (for load tests)
```

## Step 1: Cluster Setup

```bash
# Clone the public repository (skip this if you already have a local clone)
git clone https://github.com/SUNNYS28/k8s-carbon-aware-autoscaler.git
cd k8s-carbon-aware-autoscaler

# Creates cluster + installs kube-prometheus-stack + creates namespaces + sets up venv
# Optional: set GRAFANA_ADMIN_PASSWORD before running (falls back to local-only 'admin' if unset;
# never use that default on a shared or externally accessible cluster)
bash scripts/setup-cluster.sh
```

Expected output: "Setup complete! Next step: run bash scripts/build-and-deploy.sh"

Verify:
```bash
k3d cluster list     # should show carbon-autoscaler with 1/1 servers
kubectl get nodes    # should show 3 nodes Ready
kubectl get pods -n monitoring  # should show prometheus, grafana, alertmanager
```

## Step 2: Build and Deploy

```bash
# Builds all Docker images, imports into k3d, applies all manifests
bash scripts/build-and-deploy.sh
```

This takes 3-5 minutes. Expected output at the end:
```
DEPLOYMENT COMPLETE
Port-forward commands (run each in a separate terminal):
  kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80
  ...
```

Verify deployments:
```bash
kubectl get pods -n autoscaler           # should show 4 pods Running
kubectl get pods -n autoscaler-baseline  # should show 1 pod Running
kubectl get hpa -n autoscaler-baseline   # should show sample-workload-hpa
```

## Step 3: Port Forwarding

Run each of these in a **separate terminal**:

```bash
# Terminal 1: Grafana
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80

# Terminal 2: Prometheus
kubectl port-forward -n monitoring svc/prometheus-operated 9090:9090

# Terminal 3: Sample workload (autoscaler namespace)
kubectl port-forward -n autoscaler svc/sample-workload 8000:8000

# Terminal 4: Forecasting service
kubectl port-forward -n autoscaler svc/forecasting-service 8010:8001

# Terminal 5: Carbon/cost service
kubectl port-forward -n autoscaler svc/carbon-cost-service 8020:8002
```

## Step 4: Verify Each Service

```bash
# Sample workload
curl http://localhost:8000/health
# Expected: {"status":"healthy","version":"2.0.0",...}

curl http://localhost:8000/metrics | grep http_requests_total
# Expected: http_requests_total{...} 0.0 (increases under load)

# Forecasting service
curl http://localhost:8010/health
# Expected: {"status":"healthy",...}

curl -X POST http://localhost:8010/predict \
  -H "Content-Type: application/json" \
  -d '{"observations": [10,12,11,14,16,18,20], "horizon_steps": 1}'
# Expected: {"predicted_value":...,"method":"ses",...}

# Carbon/cost service
curl http://localhost:8020/health
# Expected: {"status":"healthy",...}

curl http://localhost:8020/signals
# Expected: {"carbon":{"value_gco2_kwh":...,"source":"fixture",...},"cost":{...}}

# Prometheus
curl "http://localhost:9090/api/v1/query?query=up"
# Expected: JSON with many services

# Grafana: open http://localhost:3000 in browser (user: admin; retrieve password via kubectl get secret)
```

## Step 5: Verify Controller Is Running

```bash
# Check controller logs
kubectl logs -n autoscaler deployment/carbon-controller --tail=20

# Look for structured JSON decisions like:
# {"event":"scaling_decision","action":"no_change","current_replicas":1,...}
```

## Step 6: Run Unit Tests

```bash
source .venv/bin/activate
python -m pytest tests/ -v
# Expected: 68 passed, 6 warnings
```

## Step 7: Run Linting

```bash
source .venv/bin/activate
ruff check .
# Expected: "All checks passed!"
```

## Step 8: Run Load Test

```bash
# Requires k6 installed and port-forward on port 8000 active

# Steady-state load (5 minutes)
k6 run load-tests/steady-load.js

# Spike test (generates ramp-up, spike, ramp-down)
k6 run load-tests/spike-load.js
```

Watch what happens in another terminal:
```bash
# Watch replica count change
watch kubectl get pods -n autoscaler

# Watch controller decisions
kubectl logs -n autoscaler deployment/carbon-controller -f
```

## Step 9: Evaluate Results

After the load test completes:

```bash
# Evaluate from Prometheus (needs port-forward on 9090)
source .venv/bin/activate
python scripts/evaluate.py --prometheus-url http://localhost:9090

# Or dry-run with synthetic example data (no Prometheus needed)
python scripts/evaluate.py --dry-run
```

Results are saved to:
- `results/evaluation_results.csv`
- `results/evaluation_results.json`
- `results/comparison_chart.png`

## Step 10: View Grafana Dashboard

1. Open http://localhost:3000 in browser
2. Login with username `admin` and the password configured via `GRAFANA_ADMIN_PASSWORD` (if left unset during local k3d setup, `scripts/setup-cluster.sh` uses a documented local-only `admin` fallback — never use that default on a shared or externally accessible cluster). Retrieve the active secret anytime with:
   ```bash
   kubectl get secret -n monitoring monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d; echo
   ```
3. Navigate to Dashboards → Carbon-Aware Autoscaler — Comparison Dashboard

The dashboard shows: replica counts, current vs forecast load, carbon intensity, simulated cost, and scaling decisions.

## Teardown

```bash
# Removes all project deployments and namespaces (keeps cluster)
bash scripts/teardown.sh

# To delete the entire cluster:
k3d cluster delete carbon-autoscaler
```

---

## Troubleshooting Quick Reference

| Problem | Fix |
|---|---|
| Images not found in cluster | Run build-and-deploy.sh again (builds and imports) |
| Controller not scaling | Check RBAC: `kubectl describe rolebinding carbon-controller-binding -n autoscaler` |
| HPA shows `<unknown>` | Wait 2min; metrics-server needs time to collect |
| Prometheus scrape failing | Check service monitors: `kubectl get servicemonitor -n monitoring` |
| Port already in use | Kill existing port-forward: lsof -ti:8000 | xargs kill |

See [TROUBLESHOOTING.md](TROUBLESHOOTING.md) for more details.
