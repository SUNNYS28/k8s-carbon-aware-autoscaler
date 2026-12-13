# ADR-0001: Choose k3d Over Minikube and Paid Cloud Clusters

- **Status**: Accepted
- **Context**: The project requires a real Kubernetes cluster with `metrics-server`, RBAC, Deployments, Services, HPA (`autoscaling/v2`), and `kube-prometheus-stack` (Prometheus + Grafana) without incurring cloud billing risk.
- **Decision**: Use **k3d** (k3s running inside Docker containers) locally on macOS arm64.
- **Alternatives Considered**:
  - **kind**: Similar Docker-based local Kubernetes; equally viable, but k3d was already installed and running `carbon-autoscaler` (1 server + 2 agents).
  - **Minikube**: Heavier VM/driver overhead and slower cluster start/teardown.
  - **GKE / EKS / AKS**: Risk of continuous control-plane or node charges if left running.
- **Consequences**:
  - Zero cloud cost and fast `k3d image import` without an external container registry.
  - Docker images must match the host/node architecture (`linux/arm64` on Apple Silicon).

