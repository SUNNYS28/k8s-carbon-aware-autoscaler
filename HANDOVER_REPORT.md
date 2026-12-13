# Handover Report — Cost/Carbon-Aware Kubernetes Autoscaler

**Handover Date**: 2026-12-13  
**Previous Model**: Claude Sonnet 4.6 (stopped around 2026-10-25 per `PROJECT_STATUS.md`)  
**Continuing Model**: Gemini 4 Hydrogen  
**Checkpoint Commit**: `94a8ecd` (`chore: checkpoint — handover state from Claude Sonnet 4.6`)

---

## 1. Summary of Recovered State

When resuming the workspace, Git `HEAD` was still at `806f9a2` (`chore: checkpoint — guide files before project build`), and all code, manifests, tests, scripts, and documentation created by Claude Sonnet 4.6 existed as untracked working-tree files. Before making any modifications, those files were safely committed at `94a8ecd` (excluding `.venv/`, caches, and ignored artifacts per `.gitignore`).

The local k3d cluster `carbon-autoscaler` (1 server + 2 agents, `arm64`, Kubernetes `v1.35.5+k3s1`) and `kube-prometheus-stack` in the `monitoring` namespace were running, while all pods in `autoscaler` and `autoscaler-baseline` were failing with `ErrImageNeverPull`.

---

## 2. Component-by-Component Classification

| Component | Classification | Observed Evidence |
|---|---|---|
| Python environment & tooling | **Complete and verified** | `.venv` present; `pytest tests/ -v` passes 60/60; `ruff check .` passes with 0 errors. |
| Sample workload (`sample-workload/`) | **Implemented but unverified (in cluster)** | `main.py` and `Dockerfile` implemented; pod stuck in `ErrImageNeverPull` in both namespaces. |
| Forecasting service (`forecasting-service/`) | **Implemented but unverified (in cluster)** | `forecaster.py` + `serve.py` + `prometheus_helper.py` implemented; 20 unit tests pass; integration unit mismatch identified (see Section 3). |
| Carbon & cost service (`carbon-cost-service/`) | **Implemented but unverified (in cluster)** | `carbon_provider.py` + `cost_provider.py` + `serve.py` implemented; 16 unit tests pass; pod stuck in `ErrImageNeverPull`. |
| Custom controller (`controller/`) | **Implemented but unverified (in cluster)** | `policy.py` + `main.py` + `rbac.yaml` implemented; 24 unit tests pass; pod stuck in `ErrImageNeverPull`. |
| k3d cluster & `kube-prometheus-stack` | **Complete and verified** | `carbon-autoscaler` cluster (3 Ready nodes), Prometheus, Grafana, Alertmanager, kube-state-metrics, and `metrics-server` running. |
| Baseline HPA (`k8s-manifests/hpa-baseline.yaml`) | **Partially implemented / unverified** | `sample-workload-hpa` exists in `autoscaler-baseline`, but shows `cpu: <unknown>/70%` because workload pods failed to start (`ErrImageNeverPull`). |
| Observability & Grafana (`k8s-manifests/service-monitors.yaml`, `grafana-dashboards/`) | **Partially implemented** | 5 `ServiceMonitor` objects exist in `monitoring`; `autoscaler-dashboard.json` exists on disk, but no ConfigMap provisions it into Grafana's sidecar (`grafana_dashboard: "1"`). |
| Load tests & evaluation (`load-tests/`, `scripts/evaluate.py`, `results/`) | **Partially implemented** | `steady-load.js` and `spike-load.js` exist (`daily-cycle.js` missing); `results/` only has `--dry-run` synthetic output; no live cluster evaluation run has completed. |
| Documentation (`README.md`, `PROJECT_PLAN.md`, `PROJECT_STATUS.md`, `docs/`) | **Partially implemented** | Core docs exist, `HANDOVER_REPORT.md` missing, `docs/adr/` and `docs/images/` empty, `PROJECT_STATUS.md` stale (`2026-10-25`), `PROJECT_PLAN.md` checkboxes not updated. |

---

## 3. Issues and Gaps Identified During Inspection

1. **Image architecture mismatch (`ErrImageNeverPull`)**:
   - `scripts/build-and-deploy.sh` hardcoded `--platform linux/amd64`, whereas the host and k3d cluster nodes are `arm64`.
   - `ctr -n k8s.io images ls` inside `k3d-carbon-autoscaler-agent-0` confirmed the imported images only contained `linux/amd64` manifests (`no match for platform in manifest: not found`), causing every pod with `imagePullPolicy: Never` to fail with `ErrImageNeverPull`.
2. **Script syntax bug (`scripts/setup-cluster.sh`)**:
   - Line 2 contained a stray leading backtick (`` `#!/usr/bin/env bash ``), breaking script execution if run directly.
3. **Forecast unit mismatch & unaggregated PromQL (`forecasting-service/` ↔ `controller/`)**:
   - `forecasting-service/serve.py` defaults `PROMETHEUS_METRIC_QUERY` to `rate(http_requests_total[1m])` (multiple unaggregated series in req/s), and `_synthetic_fallback` generates `10–50` req/s.
   - `controller/main.py` passed `predicted_value` directly into `PolicyInput.forecast_load`, which `controller/policy.py` compares against normalized capacity fractions (`0.30`, `0.70`, `0.90`). Without normalization and ignoring `synthetic_fallback`, raw req/s values (`> 0.90`) would erroneously force `URGENT_SCALE_UP` on every cycle.
4. **Cost deferral threshold edge case (`cost_provider.py` ↔ `controller-deployment.yaml`)**:
   - `cost_provider.py` peaks at exactly `$0.08000/hr` (at 12:00 UTC), while `CONTROLLER_COST_DEFER_THRESHOLD` was set to `0.08` with a strict `>` comparison in `policy.py`, meaning `cost_above` could never evaluate to `True`.
5. **Grafana dashboard not provisioned**:
   - `monitoring-grafana` uses `grafana-sc-dashboard` watching ConfigMaps labeled `grafana_dashboard=1`, but no ConfigMap was created or applied.
6. **Evaluation script bugs (`scripts/evaluate.py`)**:
   - `print_summary()` unconditionally printed `"DRY_RUN: All values are synthetic examples..."` even during live Prometheus runs.
   - Error rate queries could return `None` instead of `0.0` when zero errors occurred, and small `--duration-hours` windows needed safe minimum range clamping.
7. **Missing deliverables from roadmap**:
   - `load-tests/daily-cycle.js` not yet created.
   - No live cluster load test or Prometheus-backed evaluation completed.
   - `docs/images/` (architecture diagram + evaluation chart) and `docs/adr/` empty; viva/interview Q&A section needs completion.

---

## 4. Continuation Plan (Resuming from First Unfinished Task)

1. Fix `scripts/setup-cluster.sh`, `scripts/build-and-deploy.sh` (native arch detection), forecast PromQL + normalization/fallback handling, cost threshold in manifests, `scripts/evaluate.py`, and add `load-tests/daily-cycle.js`.
2. Add unit tests covering the controller forecast normalization and fallback logic, then run `pytest` and `ruff`.
3. Rebuild and import native `linux/arm64` images into k3d, provision the Grafana dashboard ConfigMap, and verify all pods in `autoscaler` and `autoscaler-baseline` are healthy and scraped by Prometheus.
4. Verify HPA metrics (`metrics-server`), controller reconciliation logs, and Grafana dashboard queries.
5. Run repeatable `k6` load tests sequentially against both `autoscaler-baseline` and `autoscaler`, plus an explicit deferral/urgent-scaling verification, and capture real measured evaluation outputs in `results/`.
6. Complete all documentation (`PROJECT_STATUS.md`, `PROJECT_PLAN.md`, `README.md`, `docs/`, `docs/images/`, `docs/adr/`, viva Q&A) strictly aligned with verified code and measured results.

