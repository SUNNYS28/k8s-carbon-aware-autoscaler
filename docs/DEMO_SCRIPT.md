# Complete Project Demonstration Guide (3–5 Minutes)

This guide walks through a complete live demonstration of the **Cost/Carbon-Aware Kubernetes Autoscaler** with exact commands, expected outputs, Grafana access instructions, and plain-English component explanations.

---

## 1. Architecture Overview (Quick Explanation for Presenters)

![System Architecture](images/architecture-diagram.png)

| Component | Namespace | Role in Plain English |
|---|---|---|
| **Sample Workload** (`:8000`) | `autoscaler` & `autoscaler-baseline` | FastAPI HTTP service with `/stress` (CPU work) and `/metrics` (request count, latency histogram, errors). |
| **Forecasting Service** (`:8001`) | `autoscaler` | Queries Prometheus for recent request rate and uses **Simple Exponential Smoothing (SES)** (`statsmodels`) to predict near-future load (`POST /predict`). |
| **Carbon & Cost Service** (`:8002`) | `autoscaler` | Returns electricity carbon intensity (`gCO2eq/kWh`, deterministic 24h fixture or optional ElectricityMaps API) and a **simulated** hourly cost (`$/hr/replica`) at `GET /signals`. |
| **Custom Controller** (`:8080`) | `autoscaler` | Runs a 60-second reconciliation loop: observes load, fetches forecast + carbon/cost signals, evaluates the safety-first policy (`controller/policy.py`), and patches Deployment replicas via Kubernetes RBAC. |
| **Baseline HPA** (`autoscaling/v2`) | `autoscaler-baseline` | Standard Kubernetes Horizontal Pod Autoscaler (`70%` CPU target, `1–5` replicas). Runs in an isolated namespace so it never conflicts with `carbon-controller`. |
| **Prometheus & Grafana** | `monitoring` | Scrapes all 5 `ServiceMonitor`s and renders the provisioned 14-panel `Carbon-Aware Autoscaler — Comparison Dashboard`. |

---

## 2. Pre-Demo Setup & Verification (2 minutes before presenting)

### Check Cluster & Pods
```bash
kubectl get nodes
kubectl get pods -n autoscaler
kubectl get pods -n autoscaler-baseline
kubectl get hpa -n autoscaler-baseline
```
**Expected output**:
- 3 nodes `Ready` (`server-0`, `agent-0`, `agent-1`).
- 4 pods `1/1 Running` in `autoscaler` (`carbon-controller`, `carbon-cost-service`, `forecasting-service`, `sample-workload`).
- `sample-workload` `1/1 Running` in `autoscaler-baseline`, and `sample-workload-hpa` showing real CPU metrics (e.g. `cpu: 8%/70%`).

### Start Port-Forwards & Retrieve Grafana Password
Run port-forwards in background or separate terminals:
```bash
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80 &
kubectl port-forward -n monitoring svc/prometheus-operated 9090:9090 &
kubectl port-forward -n autoscaler svc/sample-workload 8000:8000 &
kubectl port-forward -n autoscaler svc/forecasting-service 8010:8001 &
kubectl port-forward -n autoscaler svc/carbon-cost-service 8020:8002 &
```

Retrieve the Grafana `admin` password:
```bash
kubectl get secret -n monitoring monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

### Open Grafana Dashboard
1. Open `http://localhost:3000` in your browser.
2. Log in with username `admin` and the password printed above.
3. Navigate to **Dashboards → Carbon-Aware Autoscaler — Comparison Dashboard** (UID: `carbon-autoscaler-v1`, 14 panels showing request rate, p95 latency, replicas in both namespaces, carbon intensity, simulated cost, forecast vs observed load, and controller decision counts).

---

## 3. Live Walkthrough (3–5 Minutes)

### Minute 1 — The Problem & Baseline HPA (30s)
```bash
kubectl get hpa -n autoscaler-baseline
```
**Expected output**:
```text
NAME                  REFERENCE                    TARGETS       MINPODS   MAXPODS   REPLICAS   AGE
sample-workload-hpa   Deployment/sample-workload   cpu: 8%/70%   1         5         1          ...
```
**Talk track**: "Standard HPA only sees current CPU (`8%/70%`). It has no awareness of upcoming load, electricity carbon intensity, or compute cost."

### Minute 2 — Carbon/Cost & Forecasting Microservices (60s)
```bash
curl -s http://localhost:8020/signals | python3 -m json.tool
```
**Expected output**: JSON with `carbon.value_gco2_kwh` (`source: "fixture"` + `FIXTURE DATA` warning) and `cost.value_usd_per_replica_hour` (`source: "simulated_curve"` + `SIMULATED` note).

```bash
curl -s -X POST http://localhost:8010/predict \
  -H "Content-Type: application/json" \
  -d '{"observations":[10,12,11,14,16,18,20,22,21,23],"horizon_steps":1}' | python3 -m json.tool
```
**Expected output**: `"method": "ses"`, `"predicted_value": ~23.0`, confidence bounds, `"data_source": "provided"`.

```bash
curl -s http://localhost:8010/accuracy | python3 -m json.tool
```
**Expected output**: `"method": "ses"`, `"mae_rolling": 4.2694`, `"rmse_rolling": 5.2179` on the synthetic benchmark.

### Minute 3 — Controller Reconciliation Logs & Safety-First Policy (60s)
```bash
kubectl logs -n autoscaler deployment/carbon-controller --tail=5
```
**Expected output** (structured JSON per 60s cycle):
```json
{"event": "scaling_decision", "action": "no_change", "current_replicas": 1, "desired_replicas": 1, "current_load": 0.18, "forecast_load": 0.0244, "carbon_gco2_kwh": 422.0, "cost_usd_per_hr_simulated": 0.07719, "carbon_source": "fixture", "cost_source": "simulated_curve", "forecast_method": "ses", "patched": false, "reason": "..."}
```
**Talk track**: "Every 60 seconds, the controller logs all four signals and an exact human-readable reason. If load is moderate (70%–90%) and both carbon (`> 200`) and cost (`> $0.06/hr`) are high, it logs `defer`. If load crosses `90%`, it immediately triggers `urgent_scale_up` — safety always overrides carbon/cost deferral."

### Minute 4 — Live Scaling Under Load (90s)
Run the repeatable open-loop spike test inside the cluster (avoids `kubectl port-forward` single-pod pinning):
```bash
kubectl create configmap k6-load-scripts -n default --from-file=load-tests/ --dry-run=client -o yaml | kubectl apply -f -
kubectl run k6-demo -n default --rm -i --restart=Never --image=grafana/k6:latest -- \
  run -e BASE_URL=http://sample-workload.autoscaler.svc.cluster.local:8000 /scripts/spike-arrival-rate.js
```
Or run a quick local load burst if demonstrating quickly:
```bash
k6 run -e BASE_URL=http://localhost:8000 -e DURATION=60s load-tests/steady-load.js
```
Watch replicas scale up and check logs:
```bash
kubectl get pods -n autoscaler
kubectl logs -n autoscaler deployment/carbon-controller --tail=10
```
**Expected output**: Pods scale `1 → 3 → 5` with `"action": "urgent_scale_up"` in controller logs; Grafana panels update live within 15–30 seconds.

### Minute 5 — Evaluation Results & Unit Tests (60s)
```bash
source .venv/bin/activate
python -m pytest tests/ -v
ruff check .
python scripts/evaluate.py --prometheus-url http://localhost:9090 --duration-hours 0.1083
```
**Expected output**:
- `68 passed` in pytest, `All checks passed!` in ruff.
- `evaluate.py` writes `results/evaluation_results.csv`, `results/evaluation_results.json`, and `results/comparison_chart.png` clearly distinguishing **MEASURED** (Prometheus RPS, p95 latency, replicas), **ESTIMATED** (pod-hours), **SYNTHETIC** (carbon fixture), and **SIMULATED** (cost curve).
