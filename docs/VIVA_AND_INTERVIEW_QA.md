# Viva & Interview Questions and Answers

This guide prepares a B.Tech ICT student to present and defend the **Cost/Carbon-Aware Kubernetes Autoscaler** project clearly in academic viva voce exams and platform/SRE interviews.

---

## 1. Core Project Questions

### Q1. Why might a forecast be useful if Kubernetes already measures CPU?
**Answer**:  
The built-in Horizontal Pod Autoscaler (HPA) is **reactive**: it waits until CPU utilization crosses a target (e.g., 70%), then creates new Pods, which take 10–30 seconds (or longer for larger apps) to start and pass readiness probes. By forecasting request rate a few minutes ahead using Simple Exponential Smoothing (SES), our custom controller can detect an approaching surge earlier and start scaling proactively, reducing the window where existing Pods are overloaded.

### Q2. Why should carbon or cost signals NEVER delay urgent scaling?
**Answer**:  
In real production systems, user-facing availability and latency SLAs come first. Saving a few grams of CO₂ or a few cents of compute cost is never worth causing request timeouts, dropped connections, or high p95 latency. Therefore, `controller/policy.py` enforces a strict priority order: if `current_load >= urgent_threshold` (0.90) or `forecast_load >= urgent_threshold`, the controller immediately executes `URGENT_SCALE_UP`, bypassing both cooldowns and carbon/cost deferrals.

### Q3. How does the custom controller differ from the built-in Kubernetes HPA?
**Answer**:  
- **Baseline HPA (`autoscaling/v2`)**: Scales purely from current CPU utilization (`70%` target) inside `autoscaler-baseline`. It has no awareness of forecasted demand, grid carbon intensity, or compute cost.
- **Custom Controller (`carbon-controller`)**: Runs a 60-second reconciliation loop in `autoscaler` combining four inputs: current normalized load (from Prometheus), forecasted load (from `forecasting-service`), carbon intensity (from `carbon-cost-service`), and simulated cost. It can defer *non-urgent* scale-ups (up to `max_deferral_seconds = 300s`) when both carbon and cost are above their thresholds, while still scaling urgently under heavy load.

### Q4. Why must HPA and the custom controller NOT manage the same Deployment simultaneously?
**Answer**:  
If both HPA and `carbon-controller` watch and patch `spec.replicas` on the same Deployment, they will overwrite each other's changes (a **split-brain / controller conflict**). For example, the custom controller might defer a scale-up (`replicas=1`) while HPA tries to scale up (`replicas=3`), or vice versa, causing constant Pod creation/termination ("flapping") and invalidating any comparison. To prevent this, we isolate them in two separate namespaces (`autoscaler` and `autoscaler-baseline`) with identical `sample-workload` specs.

### Q5. How are cost savings and carbon changes estimated, and what assumptions affect them?
**Answer**:  
We first measure **average replicas** and **pod-hours** (`avg_replicas × duration_hours`) directly from Prometheus (`kube_deployment_spec_replicas`). From pod-hours, we estimate:
- **Carbon [SYNTHETIC]**: `pod_hours × watts_per_replica (10W assumed) × carbon_gco2_kwh / 1000`
- **Cost [SIMULATED]**: `pod_hours × cost_per_replica_hour ($0.05/hr baseline or sinusoidal curve)`

Key assumptions: fixed power draw per Pod (10W), no idle host base power attribution, synthetic 24-hour carbon fixture (unless a live ElectricityMaps API key is provided), and a simulated sinusoidal pricing curve. Because of these assumptions, carbon and cost numbers are explicitly labeled `[SYNTHETIC]` and `[SIMULATED]`, never claimed as real cloud savings.

### Q6. Why measure p95 latency and error rate instead of looking only at replica counts?
**Answer**:  
You can always reduce replica counts to `1` and claim 50% lower cost/carbon — if you ignore user experience! Measuring **p95 latency** (the latency below which 95% of requests complete) and **error rate** proves whether resource savings came at the cost of degraded service or whether both strategies maintained acceptable performance during load spikes.

### Q7. What happens when the forecasting service or external carbon API fails?
**Answer**:  
The system is designed for **graceful degradation**:
- If `forecasting-service` is unreachable or returns `synthetic_fallback` (no Prometheus history yet), `controller/main.py` sets `forecast_load = None` and `policy.py` falls back to `current_load` only — urgent scaling still works.
- If the ElectricityMaps API key is unset, rate-limited, or times out, `carbon_provider.py` falls back to the deterministic 24-hour local fixture and tags the reading with `source: "fixture"` or `"fixture_fallback"`.
- If Prometheus is unreachable during load lookup, `get_current_load()` falls back safely to `0.5` (neutral band) rather than crashing the loop.

### Q8. What is the difference between Measured, Estimated, Simulated, and Unverified results?
**Answer**:  
- **Measured**: Directly observed from a live tool or database (e.g., Prometheus request rate, p95 latency, error rate, HPA targets, Kubernetes Pod replica counts).
- **Estimated**: Derived mathematically from measured quantities plus documented model assumptions (e.g., `pod_hours × 10W × 300 gCO2/kWh`).
- **Simulated**: Generated by a synthetic mathematical function or fixture (e.g., our sinusoidal hourly cost curve, or `--dry-run` examples).
- **Unverified**: Code or docs written but not yet executed in the target environment.

---

## 2. Architecture & Implementation Questions (Technical / SRE Interviews)

### Q9. Walk through one 60-second reconciliation loop of your controller.
**Answer**:  
1. **Observe**: Read current `sample-workload` replica count from Kubernetes `AppsV1Api`, and query Prometheus for normalized CPU utilization (with `http_requests_total` RPS fallback).
2. **Forecast**: Call `POST /predict` on `forecasting-service`, which runs Simple Exponential Smoothing (`statsmodels`) over Prometheus `rate(http_requests_total)` history, then normalize the predicted RPS by `current_replicas × REPLICA_CAPACITY_RPS`.
3. **Signals**: Call `GET /signals` on `carbon-cost-service` for carbon intensity (`gCO2eq/kWh`) and simulated cost (`$/hr/replica`).
4. **Decide**: Pass `PolicyInput` into `evaluate(inp, cfg)` in `controller/policy.py` (pure stateless function, making it 100% unit-testable).
5. **Act**: Update deferral timer state, and if desired replicas changed (and action is not `DEFER`, `COOLDOWN`, or `NO_CHANGE`), patch `deployments/scale` via the Kubernetes API.
6. **Observe & Log**: Emit a structured JSON decision log to stdout and update Prometheus gauges/counters on `:8080/metrics`.

### Q10. Why did you choose Simple Exponential Smoothing (SES) instead of LSTM or Prophet?
**Answer**:  
For short-horizon (1–10 minute) workload prediction on recent Prometheus time series, SES is fast (<10 ms), requires only 5+ data points, has an interpretable smoothing parameter (α), and runs cleanly in a lightweight container without GPU or heavy training pipelines. Complex models like LSTM require large historical datasets and add operational overhead unjustified for this student-scale demo.

### Q11. How do you evaluate whether the forecaster is accurate?
**Answer**:  
`forecaster.py` supports `evaluate=True` holdout testing: it splits observations (e.g., 80% train / 20% test), fits SES on the training prefix, forecasts over the holdout window, and computes **MAE** (Mean Absolute Error) and **RMSE** (Root Mean Squared Error). RMSE penalizes large spikes more heavily than MAE, so `RMSE >= MAE` always holds.

### Q12. How is RBAC configured for the custom controller?
**Answer**:  
`k8s-manifests/rbac.yaml` follows **least privilege**:
- Uses a namespace-scoped `Role` and `RoleBinding` in `autoscaler` (not a `ClusterRole`).
- Grants `get, list, watch` on `deployments` and `pods`, and `get, patch, update` on `deployments/scale`.
- The controller cannot touch Pods/Deployments in `autoscaler-baseline`, `monitoring`, or `kube-system`.

### Q13. How do you prevent scaling oscillation ("flapping")?
**Answer**:  
Three mechanisms work together:
1. **Hysteresis band**: Scale-up triggers at `0.70` load, scale-down only below `0.30` load — the `0.30–0.70` deadband prevents tiny fluctuations from triggering actions.
2. **Cooldown window (`120s`)**: Non-urgent scaling actions wait at least two 60-second reconcile cycles after the last scale event.
3. **Conservative scale-down**: Scale-down removes at most `1` replica per cycle, and only when **both** current and forecasted load are below `0.30`.

### Q14. What real-world bug did you uncover when deploying to Apple Silicon k3d?
**Answer**:  
Two real-world deployment issues were diagnosed and resolved:
1. **CPU architecture mismatch (`ErrImageNeverPull`)**: `scripts/build-and-deploy.sh` originally built `--platform linux/amd64` images, whereas the k3d nodes on Apple Silicon run `linux/arm64`. With `imagePullPolicy: Never`, containerd rejected the amd64 manifests until the build script detected `uname -m` and built native `linux/arm64` images.
2. **Unit mismatch on forecast output**: `forecasting-service` returns predictions in requests/second (`req/s`), whereas `policy.py` compares against normalized capacity fractions (`0.0–1.0+`). Adding `parse_forecast_response()` in `controller/main.py` normalized RPS by `current_replicas × REPLICA_CAPACITY_RPS` and ignored `synthetic_fallback` responses when Prometheus history wasn't available yet.

### Q15. What are the main limitations of this project, and how would you extend it for production?
**Answer**:  
- **Limitations**: Single-Deployment controller without CRDs or leader election; local carbon fixture (`280–480 gCO2eq/kWh`, mean `381.25`) unless ElectricityMaps key is provided; simulated cost curve (`$0.03–$0.08/hr`, mean `$0.055`); fixed `10 W/Pod` power assumption ignoring host idle power; 60s polling loop (slower than HPA's 15s loop for sudden spikes).
- **Production extensions**: Package as a Kubernetes Operator with a Custom Resource Definition (e.g., `CarbonAwareAutoscaler`), integrate KEDA or custom metrics API adapters, query real cloud Spot/Billing APIs and multi-region scheduling (shifting batch workloads across regions, not just delaying replicas), and use carbon-aware pod power attribution via Kepler (eBPF energy monitoring).

### Q16. Why did you add an open-loop `ramping-arrival-rate` test alongside closed-loop `k6` VU tests?
**Answer**:  
In closed-loop VU tests (`spike-load.js`, `daily-cycle.js`), each Virtual User waits for the server to respond before issuing the next request. If one autoscaler has higher latency or Pod restarts, the client backs off and sends fewer total requests — meaning the two systems do not receive identical offered traffic (e.g., `3,786` vs `5,241` requests in our initial closed-loop run). Using `k6`'s `ramping-arrival-rate` executor (`spike-arrival-rate.js`) fixes the offered request rate (`2,729` vs `2,721` requests, `0%` errors) independent of server latency, enabling a true apples-to-apples comparison that revealed a `7.6%` pod-hour reduction alongside a `0.96s` vs `0.25s` ramp-up p95 latency trade-off.

### Q17. Why did `kubectl port-forward` drop during 40-VU load testing, and how did you solve it?
**Answer**:  
`kubectl port-forward svc/sample-workload` tunnels traffic to a single selected Pod rather than load-balancing across all scaled replicas, and its SPDY stream resets under heavy 40-VU concurrency or Pod termination. Running `grafana/k6` inside the cluster against the Kubernetes `ClusterIP` DNS (`sample-workload.<namespace>.svc.cluster.local:8000`) routes traffic through `kube-proxy` across every healthy Pod replica without tunnel drops.

