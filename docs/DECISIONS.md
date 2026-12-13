# Design Decisions (ADRs)

## ADR-001: Use Python for All Services

**Decision**: All services (sample workload, forecasting, carbon/cost, controller) are written in Python.

**Alternatives considered**:
- Go (better Kubernetes ecosystem, faster startup, smaller images)
- Java/Spring Boot (mature ecosystem, verbose)
- Rust (fastest, most complex)

**Rationale**:
- Python is familiar to most students (B.Tech ICT curriculum typically uses Python)
- All components can share test infrastructure and type hints
- FastAPI provides a production-quality HTTP framework with minimal boilerplate
- The kubernetes Python client supports all required operations
- Build time is shorter (no compilation step)
- statsmodels is the best available Python library for SES

**Trade-offs**:
- Slower startup than Go/Rust (not critical for this use case)
- Higher memory usage (not critical on a laptop cluster)
- Python GIL means true parallelism requires multiple processes (not needed here)

---

## ADR-002: Simple Exponential Smoothing (SES) for Forecasting

**Decision**: Use statsmodels SimpleExpSmoothing with auto-optimized alpha.

**Alternatives considered**:
- ARIMA / SARIMA (handles seasonality; complex to configure; needs more history)
- Prophet (Facebook's library; heavy dependency; overkill for 10-minute horizons)
- LSTM / Transformer (neural network; requires training data; opaque)
- Linear regression on recent slope (too simplistic, no noise smoothing)

**Rationale**:
- SES is the simplest method that produces better-than-naive forecasts for smooth trends
- Auto-optimized alpha means it adapts to the actual data characteristics
- The forecaster can explain its predictions (alpha value, fitted history)
- Fits in < 1 second with decades of data
- Passes all test cases showing reasonable behavior at boundaries
- For a 10-minute horizon on server metrics, SES is competitive with much more complex models

**Trade-offs**:
- Cannot model strong daily seasonality (SARIMA or seasonal decomposition would be needed)
- Assumes the near future resembles the recent past
- Confidence intervals are approximate (Gaussian residual assumption)

---

## ADR-003: Separate Namespaces for HPA and Custom Controller

**Decision**: Custom controller manages `autoscaler` namespace; HPA manages `autoscaler-baseline` namespace.

**Alternatives considered**:
- Same namespace, HPA disabled when controller runs (complex, error-prone sequencing)
- Same namespace, controller and HPA share control (causes immediate conflict)
- Different clusters (overkill; doubles infrastructure)

**Rationale**:
- If both controllers set replicas on the same Deployment simultaneously, they will fight each other, causing rapid oscillation or unpredictable behavior
- Separate namespaces provide clean isolation with zero chance of conflict
- Both workloads are identical in configuration — fair comparison
- Both are observed by the same Prometheus — consistent metrics

**Trade-offs**:
- Slightly more resource usage (two workload instances)
- Evaluation must compare across namespaces (handled by `evaluate.py`)

---

## ADR-004: Local Carbon Fixture Over Mandatory Live API

**Decision**: Carbon data defaults to a deterministic 24-hour fixture. Live ElectricityMaps API is opt-in via environment variable.

**Alternatives considered**:
- Always require a live API key (blocks offline development and testing)
- Cache live data with a local fallback (complex cache management)
- Generate random carbon values (non-deterministic, untestable)

**Rationale**:
- The project must run without any paid cloud service or external API dependency
- A fixture makes tests 100% reproducible and deterministic
- Students who want live data can get a free ElectricityMaps API key and add it to `.env`
- The fixture is clearly labeled FIXTURE/SYNTHETIC everywhere to prevent confusion

**Trade-offs**:
- Fixture data does not reflect actual grid conditions
- All carbon-related "insights" from the controller are based on synthetic patterns

---

## ADR-005: Simulated Sinusoidal Cost Curve

**Decision**: Cost is a sinusoidal function of UTC hour, peaking at 14:00 UTC.

**Alternatives considered**:
- Real AWS/GCP spot pricing API (requires cloud account; creates billing risk)
- Static flat cost (does not demonstrate any cost-time variation)
- Random noise (non-deterministic; poor for evaluation)

**Rationale**:
- No student should need a cloud billing account for a portfolio project
- A sinusoidal curve creates predictable peak/off-peak variation that exercises the deferral logic
- The formula is fully documented and reproducible
- Labeled SIMULATED in code, logs, dashboards, and documentation

---

## ADR-006: k3d for Local Cluster

**Decision**: Use k3d (k3s in Docker) for the local Kubernetes cluster.

**Alternatives considered**:
- kind (Kubernetes IN Docker) — also good; similar capability
- Minikube — heavier; better tooling for beginners
- Docker Desktop Kubernetes — simpler; limited configuration

**Rationale**:
- k3d was already installed in this environment (from previous work)
- k3d is faster to create/destroy clusters than Minikube
- k3d integrates well with `k3d image import` (no registry needed for local images)
- k3s is production-used (k3d ships k3s, not a toy implementation)

---

## ADR-007: 60-Second Reconcile Loop Interval

**Decision**: Controller checks and reconciles every 60 seconds.

**Alternatives considered**:
- 15 seconds (same as HPA check interval) — too chatty for student demo; Prometheus data needs time
- 30 seconds — reasonable; considered as default
- 120 seconds — too slow to demonstrate responsiveness in a short demo
- Event-driven (watch Prometheus alerts) — complex; overkill

**Rationale**:
- 60 seconds gives Prometheus time to collect fresh data (15s scrape × 2-3 samples)
- Visible enough in a demo to show the controller acting within a minute
- Slow enough that cooldown (120s) means 2 intervals pass before next action

---

## ADR-008: Cooldown of 120 Seconds (2 Reconcile Loops)

**Decision**: Default cooldown between scaling actions is 120 seconds.

**Rationale**:
- Prevents rapid oscillation (flapping)
- Ensures the workload has time to actually start new Pods before the next decision
- 120s = 2 × loop interval — ensures at least one "stable" reading between changes
- Kubernetes Pod startup typically takes 10-30 seconds; 120s gives plenty of buffer

**Override**: Urgent scaling bypasses cooldown for safety.

---

## ADR-009: SCALE_DOWN by One Replica at a Time

**Decision**: Scale-down reduces replicas by exactly 1 per decision cycle.

**Alternatives considered**:
- Scale to computed minimum immediately
- Scale by a fixed fraction

**Rationale**:
- Conservative scale-down prevents under-provisioning
- One replica per 60 seconds gives the workload time to adjust
- Load could increase before the next check — stepping down slowly is safer
- This matches the spirit of HPA's `maxScale: 1` behavior for scale-down

---

## ADR-010: Structured JSON Logs

**Decision**: All controller log messages are structured JSON.

**Rationale**:
- Machine-parseable by evaluation scripts
- Every decision includes all inputs (load, forecast, carbon, cost, cooldown state, deferral age)
- Can be streamed to log aggregation systems (ELK, Loki) without change
- Enables `grep + jq` queries to extract specific decision types
- Makes evaluation and debugging much easier than unstructured text
