# ADR-0004: Namespace Isolation and Safety-First Scaling Policy

- **Status**: Accepted
- **Context**: Running both the built-in Kubernetes HPA and a custom controller against the same Deployment causes conflicting `spec.replicas` writes and oscillation. Additionally, deferring scaling during high carbon/cost periods must never degrade availability under load spikes.
- **Decision**:
  - Isolate the custom controller in namespace `autoscaler` and the HPA baseline in namespace `autoscaler-baseline` with identical `sample-workload` Deployment specs.
  - Enforce a safety-first hierarchy in `controller/policy.py`:
    1. `URGENT_SCALE_UP` when `current_load >= urgent_threshold` (0.90) or `forecast_load >= urgent_threshold` — bypasses both cooldowns and carbon/cost deferrals.
    2. `DEFER` only for non-urgent scale-ups when **both** carbon (`> 200 gCO2eq/kWh`) and cost (`> $0.06/hr`) exceed thresholds, bounded by `max_deferral_seconds` (300s).
    3. `COOLDOWN` (120s) prevents oscillation between non-urgent actions.
    4. Conservative `SCALE_DOWN` (-1 replica per cycle) only when both current and forecast load are below `0.30`.
- **Consequences**:
  - Fair, conflict-free side-by-side comparison using identical `k6` load tests and shared Prometheus scraping.
  - Guaranteed latency/availability safety during traffic spikes, even when carbon and cost are high.

