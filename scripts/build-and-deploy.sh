#!/usr/bin/env bash
# scripts/build-and-deploy.sh
# ============================
# Build all Docker images, import them into k3d, and deploy all Kubernetes
# manifests for the Cost/Carbon-Aware Autoscaler project.
#
# Usage:
#   bash scripts/build-and-deploy.sh
#   bash scripts/build-and-deploy.sh --skip-build   # skip image build (use existing)
#
# What it does:
#   1. Builds all service Docker images (multi-arch for arm64)
#   2. Imports images into k3d (no registry needed)
#   3. Applies all Kubernetes manifests
#   4. Applies RBAC and ServiceMonitors
#   5. Waits for deployments to be ready
#   6. Prints port-forward commands

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
CLUSTER="carbon-autoscaler"
SKIP_BUILD="${1:-}"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
step()  { echo -e "${BLUE}[STEP]${NC} $*"; }
error() { echo -e "${RED}[ERROR]${NC} $*" >&2; }

# ── Detect target platform ────────────────────────────────────────────────────
ARCH="$(uname -m)"
case "${ARCH}" in
    arm64|aarch64) DEFAULT_PLATFORM="linux/arm64" ;;
    x86_64|amd64)  DEFAULT_PLATFORM="linux/amd64" ;;
    *)             DEFAULT_PLATFORM="linux/${ARCH}" ;;
esac
TARGET_PLATFORM="${TARGET_PLATFORM:-${DEFAULT_PLATFORM}}"

# ── Build images ──────────────────────────────────────────────────────────────
build_image() {
    local name="$1" tag="$2" context="$3"
    step "Building image ${name}:${tag} (${TARGET_PLATFORM})..."
    docker build \
        --platform "${TARGET_PLATFORM}" \
        -t "${name}:${tag}" \
        "${context}"
    info "  Built ${name}:${tag}"
}

import_image() {
    local name="$1" tag="$2"
    step "Importing ${name}:${tag} into k3d cluster '${CLUSTER}'..."
    k3d image import "${name}:${tag}" -c "${CLUSTER}"
    info "  Imported ${name}:${tag}"
}

if [[ "${SKIP_BUILD}" != "--skip-build" ]]; then
    info "Building Docker images..."
    build_image "sample-workload"     "v2" "${PROJECT_ROOT}/sample-workload"
    build_image "forecasting-service" "v1" "${PROJECT_ROOT}/forecasting-service"
    build_image "carbon-cost-service" "v1" "${PROJECT_ROOT}/carbon-cost-service"
    build_image "carbon-controller"   "v1" "${PROJECT_ROOT}/controller"

    info "Importing images into k3d cluster..."
    import_image "sample-workload"     "v2"
    import_image "forecasting-service" "v1"
    import_image "carbon-cost-service" "v1"
    import_image "carbon-controller"   "v1"
else
    warn "Skipping image build (--skip-build). Using existing images."
fi

# ── Apply manifests ───────────────────────────────────────────────────────────
step "Applying Kubernetes manifests..."

# Namespaces
kubectl apply -f "${PROJECT_ROOT}/k8s-manifests/namespace.yaml"

# RBAC for controller (must be before controller deployment)
kubectl apply -f "${PROJECT_ROOT}/k8s-manifests/rbac.yaml"

# Sample workload in custom controller namespace
kubectl apply -f "${PROJECT_ROOT}/k8s-manifests/sample-workload-deployment.yaml" \
    -n autoscaler

# HPA baseline in separate namespace
kubectl apply -f "${PROJECT_ROOT}/k8s-manifests/hpa-baseline.yaml"

# Supporting services (forecasting + carbon-cost)
kubectl apply -f "${PROJECT_ROOT}/k8s-manifests/services-deployment.yaml"

# Custom controller
kubectl apply -f "${PROJECT_ROOT}/k8s-manifests/controller-deployment.yaml"

# ServiceMonitors (Prometheus scraping)
kubectl apply -f "${PROJECT_ROOT}/k8s-manifests/service-monitors.yaml" || \
    warn "ServiceMonitors failed (Prometheus CRDs may not be installed) — scraping via annotations"

# Grafana dashboard ConfigMap (auto-loaded by grafana-sc-dashboard sidecar)
if [ -f "${PROJECT_ROOT}/k8s-manifests/grafana-dashboards/autoscaler-dashboard.json" ]; then
    step "Provisioning Grafana dashboard ConfigMap..."
    kubectl create configmap autoscaler-dashboard \
        -n monitoring \
        --from-file=autoscaler-dashboard.json="${PROJECT_ROOT}/k8s-manifests/grafana-dashboards/autoscaler-dashboard.json" \
        --dry-run=client -o yaml | kubectl apply -f -
    kubectl label configmap autoscaler-dashboard -n monitoring grafana_dashboard=1 --overwrite
fi

# ── Rollout restart to pick up re-imported images ─────────────────────────────
# k3d clusters may lose imported images after restart; rollout restart ensures
# pods re-pull from the freshly imported image cache.
step "Restarting deployments to pick up imported images..."
for ns_dep in \
    "autoscaler/sample-workload" \
    "autoscaler/forecasting-service" \
    "autoscaler/carbon-cost-service" \
    "autoscaler/carbon-controller" \
    "autoscaler-baseline/sample-workload"; do
    ns="${ns_dep%%/*}"
    dep="${ns_dep##*/}"
    kubectl rollout restart deployment/"${dep}" -n "${ns}" 2>/dev/null || true
done
sleep 5

# ── Wait for rollouts ─────────────────────────────────────────────────────────
step "Waiting for deployments to be ready..."
for ns_dep in \
    "autoscaler/sample-workload" \
    "autoscaler/forecasting-service" \
    "autoscaler/carbon-cost-service" \
    "autoscaler/carbon-controller" \
    "autoscaler-baseline/sample-workload"; do
    ns="${ns_dep%%/*}"
    dep="${ns_dep##*/}"
    info "  Waiting for ${ns}/${dep}..."
    kubectl rollout status deployment/"${dep}" -n "${ns}" --timeout=180s || \
        warn "Deployment ${ns}/${dep} did not become ready within timeout"
done

# ── Verify HPA ────────────────────────────────────────────────────────────────
step "Checking HPA status..."
kubectl get hpa -n autoscaler-baseline || warn "HPA not found — check metrics-server"

# ── Print access commands ─────────────────────────────────────────────────────
echo ""
echo "════════════════════════════════════════════════════════════"
echo "✅ DEPLOYMENT COMPLETE"
echo "════════════════════════════════════════════════════════════"
echo ""
echo "Port-forward commands (run each in a separate terminal):"
echo ""
echo "  # Grafana (user: admin; retrieve password with: kubectl get secret -n monitoring monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d; echo)"
echo "  kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80"
echo ""
echo "  # Prometheus"
echo "  kubectl port-forward -n monitoring svc/prometheus-operated 9090:9090"
echo ""
echo "  # Sample workload (autoscaler namespace)"
echo "  kubectl port-forward -n autoscaler svc/sample-workload 8000:8000"
echo ""
echo "  # Sample workload (baseline namespace)"
echo "  kubectl port-forward -n autoscaler-baseline svc/sample-workload 8001:8000"
echo ""
echo "  # Forecasting service"
echo "  kubectl port-forward -n autoscaler svc/forecasting-service 8010:8001"
echo ""
echo "  # Carbon/cost service"
echo "  kubectl port-forward -n autoscaler svc/carbon-cost-service 8020:8002"
echo ""
echo "Quick checks:"
echo "  kubectl get pods -n autoscaler"
echo "  kubectl get pods -n autoscaler-baseline"
echo "  kubectl get hpa -n autoscaler-baseline"
echo "  kubectl logs -n autoscaler deployment/carbon-controller --tail=20"
echo ""
