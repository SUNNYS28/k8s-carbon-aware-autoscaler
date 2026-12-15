#!/usr/bin/env bash
# scripts/run-demo.sh
# ===================
# 3–5 minute live demo script for the Cost/Carbon-Aware Kubernetes Autoscaler.
# Runs a spike load test against both namespaces and shows scaling decisions.
#
# Prerequisites:
#   - All services deployed (run build-and-deploy.sh first)
#   - Grafana accessible at http://localhost:3000
#
# Usage:
#   bash scripts/run-demo.sh

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
step()  { echo -e "${BLUE}[STEP]${NC} $*"; }
demo()  { echo -e "${YELLOW}[DEMO]${NC} $*"; }

# ── Port-forward services ─────────────────────────────────────────────────────
step "Starting port-forwards (background)..."
kubectl port-forward -n autoscaler svc/sample-workload 8000:8000 &>/dev/null &
PF_CUSTOM=$!
kubectl port-forward -n autoscaler-baseline svc/sample-workload 8001:8000 &>/dev/null &
PF_BASELINE=$!
sleep 3

cleanup() {
    kill "${PF_CUSTOM}" "${PF_BASELINE}" 2>/dev/null || true
}
trap cleanup EXIT

# ── Verify services are up ────────────────────────────────────────────────────
step "Verifying services..."
for url_label in "http://localhost:8000/health:custom-controller-workload" "http://localhost:8001/health:hpa-baseline-workload"; do
    url="${url_label%%:*}"
    label="${url_label##*:}"
    if curl -sf "$url" &>/dev/null; then
        info "  ✓ ${label} is up"
    else
        info "  ⚠ ${label} not responding (may still be starting)"
    fi
done

# ── Show current state ────────────────────────────────────────────────────────
demo "Current replica counts (before load):"
kubectl get pods -n autoscaler --no-headers | grep "sample-workload" | wc -l | xargs echo "  autoscaler namespace pods:"
kubectl get pods -n autoscaler-baseline --no-headers | grep "sample-workload" | wc -l | xargs echo "  autoscaler-baseline namespace pods:"

# ── Run load test against HPA baseline ───────────────────────────────────────
step "Running spike load test against HPA BASELINE (autoscaler-baseline)..."
demo "Watch: kubectl get pods -n autoscaler-baseline -w"
k6 run \
    -e BASE_URL=http://localhost:8001 \
    --out json="${PROJECT_ROOT}/results/k6-baseline.json" \
    "${PROJECT_ROOT}/load-tests/spike-load.js" \
    2>&1 | tail -20 || true

info "HPA baseline test complete"
sleep 10

# ── Show HPA response ─────────────────────────────────────────────────────────
demo "HPA baseline replica state after load:"
kubectl get hpa -n autoscaler-baseline
kubectl get pods -n autoscaler-baseline | grep sample-workload

# ── Run load test against Custom Controller ───────────────────────────────────
step "Running spike load test against CUSTOM CONTROLLER (autoscaler)..."
demo "Watch controller decisions: kubectl logs -n autoscaler deployment/carbon-controller -f"
k6 run \
    -e BASE_URL=http://localhost:8000 \
    --out json="${PROJECT_ROOT}/results/k6-custom.json" \
    "${PROJECT_ROOT}/load-tests/spike-load.js" \
    2>&1 | tail -20 || true

info "Custom controller test complete"
sleep 10

# ── Show controller response ──────────────────────────────────────────────────
demo "Custom controller replica state after load:"
kubectl get pods -n autoscaler | grep sample-workload
kubectl logs -n autoscaler deployment/carbon-controller --tail=20 2>/dev/null || \
    info "(controller logs not available — check if controller pod is running)"

# ── Run evaluation ────────────────────────────────────────────────────────────
step "Running evaluation (queries Prometheus)..."
# Start Prometheus port-forward temporarily
kubectl port-forward -n monitoring svc/prometheus-operated 9090:9090 &>/dev/null &
PF_PROM=$!
trap "kill ${PF_CUSTOM} ${PF_BASELINE} ${PF_PROM} 2>/dev/null || true" EXIT
sleep 3

if [ -f "${PROJECT_ROOT}/.venv/bin/python3" ]; then
    "${PROJECT_ROOT}/.venv/bin/python3" "${PROJECT_ROOT}/scripts/evaluate.py" \
        --prometheus-url http://localhost:9090 \
        --output-dir "${PROJECT_ROOT}/results" \
        --duration-hours 0.5 || \
    info "Prometheus evaluation failed; trying dry-run mode..."
    "${PROJECT_ROOT}/.venv/bin/python3" "${PROJECT_ROOT}/scripts/evaluate.py" --dry-run \
        --output-dir "${PROJECT_ROOT}/results"
else
    python3 "${PROJECT_ROOT}/scripts/evaluate.py" --dry-run \
        --output-dir "${PROJECT_ROOT}/results"
fi

demo ""
demo "Demo complete! Results in: ${PROJECT_ROOT}/results/"
demo "Open Grafana: http://localhost:3000 (user: admin; retrieve password from monitoring-grafana secret)"
demo "  → Dashboards → Carbon-Aware Autoscaler"
demo ""
