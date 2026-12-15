# Troubleshooting Guide

## 1. Installation Issues

### `k3d cluster create` fails
```
Error: Docker daemon is not running.
```
**Fix**: Start Docker Desktop. Wait for the whale icon to appear in the menu bar.

---

### `helm install` times out
```
Error: context deadline exceeded
```
**Fix**:
```bash
# Check pod status
kubectl get pods -n monitoring -w

# If ImagePullBackOff:
kubectl describe pod -n monitoring <pod-name> | grep -A5 Events

# Usually a slow image download - just wait longer or retry
helm upgrade --install monitoring ... --timeout 600s
```

---

### pip install fails for scipy / numpy
```
error: metadata-generation-failed
```
**Fix**: Ensure you're using Python >= 3.11. Scipy requires compiled wheels.
```bash
python3 --version  # should be 3.11+

# If using system Python 3.14, try:
pip install numpy scipy statsmodels --prefer-binary
```

---

## 2. Image Loading Issues

### Pods stuck in `ErrImagePull` or `ImagePullBackOff`
```
Failed to pull image "sample-workload:v2": rpc error: ...not found
```
**Fix**: Images must be imported into k3d after building:
```bash
# Rebuild and reimport
docker build -t sample-workload:v2 sample-workload/
k3d image import sample-workload:v2 -c carbon-autoscaler
kubectl rollout restart deployment/sample-workload -n autoscaler
```

---

### `imagePullPolicy: Never` or `ErrImageNeverPull` (image not found / wrong arch)
**Cause**: Either the image is in Docker Desktop's local registry and not imported into k3d, or the image was built for `linux/amd64` on an `arm64` Apple Silicon node (`no match for platform in manifest`).
**Fix**: Always build for the host/node architecture (`bash scripts/build-and-deploy.sh` detects `uname -m` automatically) and run `k3d image import`.

---

## 3. Kubernetes Issues

### Controller pod stuck in `CrashLoopBackOff`
```bash
# Check logs
kubectl logs -n autoscaler deployment/carbon-controller --previous

# Common causes:
# 1. RBAC error: forbidden: ...
kubectl describe rolebinding carbon-controller-binding -n autoscaler

# 2. Forecasting/carbon service not ready yet
# Wait 60 seconds; the controller will retry

# 3. Python import error
kubectl logs -n autoscaler deployment/carbon-controller | head -20
```

---

### RBAC error: `forbidden: User "system:serviceaccount:autoscaler:carbon-controller" cannot...`
**Fix**:
```bash
kubectl apply -f k8s-manifests/rbac.yaml

# Verify the service account exists
kubectl get serviceaccount carbon-controller -n autoscaler

# Verify the binding
kubectl get rolebinding carbon-controller-binding -n autoscaler -o yaml
```

---

### HPA shows `<unknown>` for CPU metrics
```bash
kubectl get hpa -n autoscaler-baseline
# Shows: TARGETS: <unknown>/70%
```
**Cause**: metrics-server is not ready yet. Wait 2 minutes.
**Fix**:
```bash
# Check metrics-server
kubectl get pods -n kube-system | grep metrics-server

# Verify it's returning node metrics
kubectl top nodes

# Verify it's returning pod metrics
kubectl top pods -n autoscaler-baseline

# If metrics-server not installed:
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
```

---

## 4. Prometheus Scraping Issues

### ServiceMonitors not working
**Symptom**: Metrics appear in `/metrics` endpoint but Prometheus shows no data.
```bash
# Check if ServiceMonitors are being applied
kubectl get servicemonitor -n autoscaler

# Check Prometheus targets (via port-forward)
kubectl port-forward -n monitoring svc/prometheus-operated 9090:9090
# Visit: http://localhost:9090/targets
# Look for autoscaler targets and check for errors

# Check if prometheus picks up ServiceMonitors from autoscaler namespace
kubectl get prometheus -n monitoring -o yaml | grep serviceMonitorNamespaceSelector
```

**Workaround if ServiceMonitors don't work**: The workload has `prometheus.io/scrape: "true"` annotations. Enable annotation-based scraping in Prometheus by adding to its config:
```yaml
prometheus.prometheusSpec.podMonitorSelectorNilUsesHelmValues: false
prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues: false
```

---

### No metrics in Prometheus from sample workload
```bash
# Verify the workload exposes metrics
kubectl port-forward -n autoscaler svc/sample-workload 8000:8000
curl http://localhost:8000/metrics | head -20

# Check if the pod has the annotation
kubectl get pod -n autoscaler -l app=sample-workload -o json | \
  python3 -m json.tool | grep "prometheus.io"
```

---

## 5. Grafana Issues

### Cannot login to Grafana
**Username**: `admin`

If `GRAFANA_ADMIN_PASSWORD` was unset when running `scripts/setup-cluster.sh`, the local k3d demo setup falls back to `admin` (for isolated local development only — never use the default password on a shared or externally accessible cluster).

Retrieve the active password from Kubernetes:
```bash
kubectl get secret -n monitoring monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

---

### Dashboard not showing any data
**Cause**: Prometheus data source might be misconfigured.
```bash
# In Grafana UI:
# Settings → Data Sources → Prometheus
# URL should be: http://prometheus-operated:9090

# Verify: test the connection
```

---

## 6. Port-Forward Issues

### Address already in use
```bash
# Find what's using port 8000
lsof -ti:8000
# Kill it
lsof -ti:8000 | xargs kill -9

# Or use a different local port
kubectl port-forward -n autoscaler svc/sample-workload 8888:8000
```

---

### Port-forward disconnects after a while
**Cause**: kubectl port-forward times out on idle connections.
**Fix**: Use a loop or a multiplexer:
```bash
while true; do
  kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80
  echo "Port-forward dropped, reconnecting in 3s..."
  sleep 3
done
```

---

## 7. Controller-Specific Issues

### Controller always shows NO_CHANGE (not scaling)
**Possible causes**:
1. **Prometheus unavailable** → controller uses fallback load (0.5), which is in the no-change band
2. **Forecasting service unavailable** → controller uses only current load
3. **cooldown_seconds** too high → scaling just happened
4. **Load test not running** → nothing to scale for

**Debug**:
```bash
kubectl logs -n autoscaler deployment/carbon-controller --tail=30 | \
  python3 -m json.tool 2>/dev/null || \
  kubectl logs -n autoscaler deployment/carbon-controller --tail=30
```

Look for `"current_load"` — if it's 0.5 constantly, Prometheus is not reachable from the controller pod.

---

### Controller scaling too aggressively (flapping)
**Fix**: Increase `CONTROLLER_COOLDOWN_SECONDS` in controller-deployment.yaml:
```yaml
env:
  - name: CONTROLLER_COOLDOWN_SECONDS
    value: "180"  # default: 120
```

---

## 8. Load Test Issues

### k6 cannot connect
```
ERRO[0000] dial tcp [::1]:8000: connect: connection refused
```
**Fix**: Make sure port-forward is running:
```bash
kubectl port-forward -n autoscaler svc/sample-workload 8000:8000
```

---

### `kubectl port-forward` drops under 40-VU k6 load
**Cause**: `kubectl port-forward svc/...` pins traffic to a single backend Pod and can reset under high concurrency or Pod scaling.
**Fix**: Run `grafana/k6` inside the cluster targeting `http://sample-workload.<namespace>.svc.cluster.local:8000` so Kubernetes `ClusterIP` load-balances across all scaled Pods.

---

### k6 not installed
**Fix** (macOS):
```bash
brew install k6
```
Or download from https://k6.io/docs/getting-started/installation/

---

## 9. Evaluation Script Issues

### `matplotlib not available`
```bash
source .venv/bin/activate
pip install matplotlib
```

### Prometheus query returns None
**Cause**: No metrics collected yet (no load test run).
**Fix**: Run a quick curl load first:
```bash
for i in $(seq 1 100); do curl -s http://localhost:8000/ > /dev/null; done
# Wait 30 seconds for Prometheus to scrape
python scripts/evaluate.py --prometheus-url http://localhost:9090
```

### Use dry-run if cluster is unavailable
```bash
python scripts/evaluate.py --dry-run
# Generates labeled synthetic example output
```

---

## 10. Common Error Messages

| Error | Likely cause | Fix |
|---|---|---|
| `No module named kubernetes` | venv not activated | `source .venv/bin/activate` |
| `Error from server (Forbidden)` | RBAC not applied | `kubectl apply -f k8s-manifests/rbac.yaml` |
| `ImagePullBackOff` | Image not in k3d | `k3d image import ... -c carbon-autoscaler` |
| `Unable to connect to server` | Wrong kubectl context | `kubectl config use-context k3d-carbon-autoscaler` |
| `No resources found in autoscaler namespace` | Namespace not created | `kubectl apply -f k8s-manifests/namespace.yaml` |
| `connection refused :9090` | Prometheus port-forward not running | `kubectl port-forward ... 9090:9090` |
