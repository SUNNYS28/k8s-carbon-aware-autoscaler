#!/usr/bin/env bash
# scripts/setup-cluster.sh
# ========================
# Set up the local k3d cluster and install prerequisites.
# This script is IDEMPOTENT — safe to run multiple times.
#
# What it does:
#   1. Verifies required tools are installed
#   2. Creates the k3d cluster (if not already running)
#   3. Verifies Prometheus/Grafana stack is deployed (via Helm if needed)
#   4. Creates project namespaces
#   5. Sets up Python virtualenv
#
# Usage:
#   bash scripts/setup-cluster.sh
#
# Requirements: docker, kubectl, k3d, helm, python3

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
error() { echo -e "${RED}[ERROR]${NC} $*" >&2; }

# ── Check required tools ──────────────────────────────────────────────────────
info "Checking required tools..."
for tool in docker kubectl k3d helm python3; do
    if ! command -v "$tool" &>/dev/null; then
        error "Required tool not found: $tool"
        exit 1
    fi
    info "  ✓ $tool $(${tool} --version 2>/dev/null | head -1 || echo 'ok')"
done

# ── Docker check ──────────────────────────────────────────────────────────────
if ! docker info &>/dev/null; then
    error "Docker daemon is not running. Please start Docker Desktop."
    exit 1
fi

# ── k3d cluster ───────────────────────────────────────────────────────────────
CLUSTER_NAME="carbon-autoscaler"
if k3d cluster list | grep -q "^${CLUSTER_NAME}"; then
    info "Cluster '${CLUSTER_NAME}' already exists — reusing it."
else
    info "Creating k3d cluster '${CLUSTER_NAME}'..."
    k3d cluster create "${CLUSTER_NAME}" \
        --servers 1 \
        --agents 2 \
        --port "8080:80@loadbalancer" \
        --wait
    info "Cluster created."
fi

# ── Wait for cluster ──────────────────────────────────────────────────────────
info "Waiting for cluster nodes to be Ready..."
kubectl wait --for=condition=Ready nodes --all --timeout=120s

# ── Prometheus / Grafana stack ────────────────────────────────────────────────
if kubectl get deployment monitoring-grafana -n monitoring &>/dev/null; then
    info "kube-prometheus-stack already deployed in 'monitoring' namespace — skipping."
else
    info "Adding prometheus-community Helm repo..."
    helm repo add prometheus-community https://prometheus-community.github.io/helm-charts || true
    helm repo update

    GRAFANA_ADMIN_PASSWORD="${GRAFANA_ADMIN_PASSWORD:-admin}"
    if [ "${GRAFANA_ADMIN_PASSWORD}" = "admin" ]; then
        warn "Using default local-only Grafana admin password fallback. Never use this default on a shared or externally accessible cluster — set GRAFANA_ADMIN_PASSWORD instead."
    fi

    info "Installing kube-prometheus-stack (this takes 2–3 minutes)..."
    kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -
    helm upgrade --install monitoring prometheus-community/kube-prometheus-stack \
        --namespace monitoring \
        --set "grafana.adminPassword=${GRAFANA_ADMIN_PASSWORD}" \
        --set prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues=false \
        --set prometheus.prometheusSpec.podMonitorSelectorNilUsesHelmValues=false \
        --wait --timeout=300s
    info "kube-prometheus-stack deployed."
fi

# ── Project namespaces ────────────────────────────────────────────────────────
info "Creating project namespaces..."
kubectl apply -f "${PROJECT_ROOT}/k8s-manifests/namespace.yaml"

# ── Python virtualenv ─────────────────────────────────────────────────────────
VENV_DIR="${PROJECT_ROOT}/.venv"
if [ ! -d "${VENV_DIR}" ]; then
    info "Creating Python virtualenv at ${VENV_DIR}..."
    python3 -m venv "${VENV_DIR}"
fi

info "Installing Python dependencies..."
"${VENV_DIR}/bin/pip" install --quiet --upgrade pip
# Install all service requirements
for req_file in \
    "${PROJECT_ROOT}/sample-workload/requirements.txt" \
    "${PROJECT_ROOT}/forecasting-service/requirements.txt" \
    "${PROJECT_ROOT}/carbon-cost-service/requirements.txt" \
    "${PROJECT_ROOT}/controller/requirements.txt"; do
    if [ -f "$req_file" ]; then
        "${VENV_DIR}/bin/pip" install --quiet -r "$req_file"
    fi
done
# Install dev dependencies
"${VENV_DIR}/bin/pip" install --quiet pytest ruff matplotlib

info ""
info "✅ Setup complete!"
info ""
info "Next step: run  bash scripts/build-and-deploy.sh"
