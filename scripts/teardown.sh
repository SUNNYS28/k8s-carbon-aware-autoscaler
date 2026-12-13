#!/usr/bin/env bash
# scripts/teardown.sh
# ===================
# Tear down all project resources (pods, services, namespaces).
# Does NOT delete the k3d cluster or monitoring stack unless --full is passed.
#
# Usage:
#   bash scripts/teardown.sh          # remove project namespaces only
#   bash scripts/teardown.sh --full   # also delete k3d cluster

set -euo pipefail
FULL="${1:-}"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }

info "Removing project namespaces (autoscaler, autoscaler-baseline)..."
kubectl delete namespace autoscaler --ignore-not-found
kubectl delete namespace autoscaler-baseline --ignore-not-found

if [[ "${FULL}" == "--full" ]]; then
    warn "Deleting k3d cluster 'carbon-autoscaler' (this removes all cluster state)..."
    k3d cluster delete carbon-autoscaler || warn "Cluster not found or already deleted"
    info "Cluster deleted."
else
    info "k3d cluster and monitoring stack preserved."
    info "To completely remove: bash scripts/teardown.sh --full"
fi

info "Teardown complete."
