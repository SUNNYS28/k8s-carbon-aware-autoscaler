# ADR-0002: Python for All Services and the Custom Controller

- **Status**: Accepted
- **Context**: The guide allows either Go (`client-go`) or Python (`kubernetes` client) for the custom controller, alongside Python for FastAPI services and `statsmodels` forecasting.
- **Decision**: Implement all four services (`sample-workload`, `forecasting-service`, `carbon-cost-service`, and `controller`) in Python 3.12+.
- **Alternatives Considered**:
  - **Go (`client-go`)**: Industry standard for production Kubernetes operators, lower memory footprint, but splits the codebase across two languages and adds Go module/build complexity for a B.Tech ICT student project.
- **Consequences**:
  - Unified toolchain (`pytest`, `ruff`, FastAPI, `prometheus-client`) across the entire repository.
  - Explicit scoping: this is a student-scale single-Deployment reconciliation loop without CRDs or leader election.

