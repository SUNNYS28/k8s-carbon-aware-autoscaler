# Demo Script: 3-5 Minute Walkthrough

This script guides a 3-5 minute live demonstration of the Cost/Carbon-Aware Kubernetes Autoscaler. All commands assume the cluster is running and port-forwards are active.

---

## Pre-Demo Checklist (5 minutes before)

```bash
# Verify all pods are running
kubectl get pods -n autoscaler
kubectl get pods -n autoscaler-baseline
kubectl get hpa -n autoscaler-baseline

# Open browser tabs:
# - Grafana: http://localhost:3000 (admin/admin)
# - Prometheus: http://localhost:9090

# Start Grafana port-forward if not active:
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80 &
kubectl port-forward -n monitoring svc/prometheus-operated 9090:9090 &
kubectl port-forward -n autoscaler svc/sample-workload 8000:8000 &
kubectl port-forward -n autoscaler svc/forecasting-service 8010:8001 &
kubectl port-forward -n autoscaler svc/carbon-cost-service 8020:8002 &
```

---

## Demo Minute 1: The Problem (30 seconds)

**Say**: "Kubernetes' built-in HPA scales based on current CPU — it's reactive. It doesn't know about future load, how carbon-intensive the electricity is right now, or whether compute is expensive at this moment. This project adds those three signals to the scaling decision."

**Show**: `kubectl get hpa -n autoscaler-baseline`

```
NAME                  REFERENCE                   TARGETS   MINPODS  MAXPODS  REPLICAS
sample-workload-hpa   Deployment/sample-workload   15%/70%   1        5        1
```

**Say**: "This is the standard HPA — it knows CPU is 15% and target is 70%. That's all it knows."

---

## Demo Minute 2: Architecture (60 seconds)

**Show**: The architecture diagram in README.md or draw it out.

**Say**: "Our custom controller adds a forecasting service, a carbon signal, and a simulated cost signal. The controller combines all four inputs — current load, predicted load, carbon intensity, and cost — to decide how many replicas to run."

**Show** the controller logs:
```bash
kubectl logs -n autoscaler deployment/carbon-controller --tail=5
```

**Say**: "Every 60 seconds, the controller logs a structured JSON decision record showing every input and the exact reason for its decision."

---

## Demo Minute 3: Live Services (60 seconds)

**Show the carbon/cost signal**:
```bash
curl http://localhost:8020/signals | python3 -m json.tool
```

**Say**: "This returns the current carbon intensity — right now using a synthetic fixture since we don't have an API key. It shows 'source: fixture' so we know it's not real data. Cost is simulated too — clearly labeled."

**Show the forecast**:
```bash
curl -X POST http://localhost:8010/predict \
  -H "Content-Type: application/json" \
  -d '{"observations":[10,12,11,14,16,18,20,22,21,23],"horizon_steps":1}' \
  | python3 -m json.tool
```

**Say**: "The forecasting service uses Simple Exponential Smoothing — a weighted average that gives more importance to recent observations. Here it predicts the next value will be around X, using SES."

---

## Demo Minute 4: Scaling in Action (90 seconds)

**Trigger a spike**:
```bash
# Terminal 1: Watch pods
watch kubectl get pods -n autoscaler

# Terminal 2: Generate load
for i in $(seq 1 200); do curl -s http://localhost:8000/stress?duration_ms=200 & done
wait
```

OR with k6:
```bash
k6 run load-tests/spike-load.js
```

**Point to Grafana** (if dashboard is set up) or show controller logs:
```bash
kubectl logs -n autoscaler deployment/carbon-controller -f
```

**Say**: "As load increases above 90% (the urgent threshold), the controller issues an URGENT_SCALE_UP — this overrides any cooldown or deferral. Carbon and cost signals cannot block an urgent scale."

**Wait for scale-up decision** (up to 60 seconds), then show:
```bash
kubectl get pods -n autoscaler
```

**Say**: "The controller has added a replica. Meanwhile, in the baseline namespace, the HPA is also responding — but only to CPU, and with no forecast awareness."

---

## Demo Minute 5: Evaluation and Results (60 seconds)

```bash
source .venv/bin/activate
# Quick offline demo output:
python scripts/evaluate.py --dry-run
# Or query live Prometheus after running a load test:
python scripts/evaluate.py --prometheus-url http://localhost:9090 --duration-hours 0.12
```

**Show output**:
```
EVALUATION SUMMARY
Metric                                  Custom          HPA       Diff
Avg Request Rate (req/s)               25.3000      25.1000      +0.8%
p95 Latency (s)                         0.0850       0.0820      +3.7%
Avg Replicas                            2.1000       2.4000     -12.5%
Carbon gCO2 [SYNTHETIC]                 6.3000       7.2000     -12.5%
```

**Say**: "This is dry-run output — labeled as synthetic examples, not real measurements. In a real run with Prometheus data, we'd see actual measured values. Notice both strategies maintain similar latency. The custom controller uses fewer replicas on average because it defers scaling during high-carbon/cost windows. But notice: the difference is modest, and we're honest that carbon values are synthetic estimates."

**Show** `results/comparison_chart.png`:
```bash
open results/comparison_chart.png
```

---

## Key Points to Emphasize

1. **Safety first**: Urgent scaling NEVER waits for carbon/cost — latency is always the priority.

2. **Honest labeling**: Every simulated/synthetic value is clearly marked in code, logs, and outputs. We don't claim to be saving real money or real CO₂.

3. **Testable**: 63 unit tests cover all policy, forecasting, and signal provider edge cases. Run `python -m pytest tests/ -v` — all pass.

4. **Explainable**: Every controller decision has a structured reason string logged to stdout.

5. **Student-scope**: This is explicitly a student-scale reconciliation controller, not a production operator. No CRDs, no leader election, single Deployment.

---

## Questions to Anticipate

**"Does this actually save carbon in production?"**
"We can only measure that with real carbon intensity data and a real workload. This project demonstrates the mechanism and measures relative replica usage. Actual carbon savings depend on many factors beyond the scope of this demo."

**"Why not just use KEDA or other existing tools?"**
"KEDA and Kubernetes Event Driven Autoscaler are production tools for this use case. Building it from scratch is the learning objective — understanding the reconciliation loop, RBAC, and signal integration. A real deployment would use KEDA + a carbon API plugin."

**"What happens if the carbon API is down?"**
"The controller falls back to fixture data with a warning. Urgent scaling still works. The fixture is clearly labeled. See the controller logs: 'source: fixture_fallback'."

For a full list of 15 academic viva and SRE interview questions with answers, see [VIVA_AND_INTERVIEW_QA.md](VIVA_AND_INTERVIEW_QA.md).
