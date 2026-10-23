# Cost/Carbon-Aware Kubernetes Autoscaler — Project Guide

## 1. Project Overview

**Problem statement**: Kubernetes' built-in Horizontal Pod Autoscaler (HPA) reacts only to *current* CPU/memory metrics. It doesn't anticipate load, and it has no concept of cost or carbon intensity — it will happily scale up during an expensive/high-carbon period just as readily as a cheap/clean one.

**What you're building**: A custom Kubernetes controller that makes scaling decisions using three signals instead of one:
1. **Forecasted load** (not just current load) — predict demand a few minutes ahead.
2. **Grid carbon intensity** — some hours/regions have dirtier electricity than others.
3. **Cost signal** — simulate or use real spot-pricing patterns.

The output is a controller that can defer non-urgent scaling to cleaner/cheaper windows, and a dashboard quantifying the savings vs. a baseline HPA.

**Core engineering skills demonstrated**: control loop design, Kubernetes API/operator patterns, time-series forecasting, observability (metrics/dashboards), and systems evaluation methodology. This is a strong project for platform engineering / SRE / cloud roles specifically because it shows you can reason about tradeoffs (latency vs. cost vs. carbon), not just train a model.

---

## 2. Architecture

```
┌─────────────────┐     ┌──────────────────────┐
│  Sample workload │────▶│  Prometheus (metrics) │
│  (load-testable) │     └──────────┬───────────┘
└─────────────────┘                │
                                    ▼
                        ┌───────────────────────┐
                        │  Forecasting service    │
                        │  (predicts load, t+N)   │
                        └──────────┬─────────────┘
                                   │
        ┌──────────────────┐      │      ┌─────────────────────┐
        │ Carbon intensity │──────┼──────│  Cost/pricing signal │
        │  API (free tier) │      │      │  (simulated/static)  │
        └──────────────────┘      │      └─────────────────────┘
                                   ▼
                        ┌───────────────────────┐
                        │  Custom Controller      │
                        │  (watch/reconcile loop) │
                        └──────────┬─────────────┘
                                   ▼
                        ┌───────────────────────┐
                        │  Kubernetes API         │
                        │  (scale Deployment)     │
                        └──────────┬─────────────┘
                                   ▼
                        ┌───────────────────────┐
                        │  Grafana Dashboard       │
                        │  (cost/carbon saved,     │
                        │   latency comparison)    │
                        └───────────────────────┘
```

---

## 3. Detailed Roadmap (12 weeks, all free-tier)

### Phase 0 — Setup (Week 1)
- Install: Docker Desktop (free), `kubectl`, and **k3d** (lightweight K8s-in-Docker, free, runs entirely local — no cloud bill risk at all). Alternative: `kind`. Avoid GKE/EKS free trials until the very end if you want zero billing risk.
- Create a sample workload: a simple stateless API (e.g., FastAPI "echo" service) you can scale and load-test. Containerize it with a `Dockerfile`.
- Push the base image to **GitHub Container Registry (ghcr.io)** — free for public repos, integrates with GitHub Actions later.

**Deliverable**: local cluster running your sample app, reachable via `kubectl port-forward`.

### Phase 1 — Observability baseline (Weeks 2-3)
- Install `kube-prometheus-stack` via Helm (free, open-source) — gives you Prometheus + Grafana + default K8s dashboards in one shot.
- Instrument your sample app to expose custom metrics (e.g., request rate, latency) using `prometheus_client` (Python).
- Learn enough PromQL to query request rate and pod CPU usage over time.
- Set up the default HPA on your deployment as your **baseline** to compare against later.

**Deliverable**: Grafana dashboard showing live metrics from your sample app + baseline HPA behavior under load.

### Phase 2 — Load generation & data collection (Week 4)
- Use **k6** (free, open-source, scriptable) to generate synthetic traffic patterns — steady, spiky, daily-cycle-like.
- Export historical metrics from Prometheus (or log them to CSV) to build a training set for forecasting.

**Deliverable**: a labeled dataset of load-over-time you can train a forecaster on, plus repeatable k6 scripts.

### Phase 3 — Forecasting model (Weeks 5-6)
- Start simple: exponential smoothing or a small **Prophet** model (free, open-source) predicting load N minutes ahead. Only move to LSTM if the simpler model clearly underfits — don't over-invest here relative to the controller work.
- Wrap the forecaster in a small Python service with a REST endpoint (`/predict`) so the controller can query it.

**Deliverable**: a forecasting microservice with measurable accuracy (MAE/RMSE) against held-out data.

### Phase 4 — Carbon & cost signals (Week 7)
- Sign up for **ElectricityMaps** free-tier API (or **WattTime**, also has a free tier) for real-time/historical grid carbon intensity by region.
- For cost, you likely won't have access to real spot-pricing without a cloud account — simulate it instead: define a synthetic hourly cost curve (e.g., mirroring typical cloud demand pricing patterns) and document that it's simulated. This is a legitimate and common approach in student/research projects — just be explicit about it in your README.

**Deliverable**: a small service or cached dataset providing carbon intensity + simulated cost by time-of-day.

### Phase 5 — Custom controller (Weeks 8-9, the core of the project)
- Choose **Go** with `client-go` (the native, best-documented path — most real K8s controllers are written this way, and it's a strong resume signal) *or* Python with the `kubernetes` client library if you want to stay in one language. Go is recommended if you have the bandwidth to learn it; Python is fine if you want to move faster.
- Implement a reconcile loop:
  1. Watch target Deployment.
  2. Query forecaster + carbon/cost signal.
  3. Apply a decision policy (e.g., "if forecast says scale-up is needed AND carbon intensity is high AND urgency is low, delay by X minutes; otherwise scale immediately").
  4. Call the K8s API to update replica count.
- Guard against oscillation (flapping) — add cooldown windows, same as real HPAs do.

**Deliverable**: a working custom controller deployed as a Pod in your cluster, actively scaling your sample workload.

### Phase 6 — Evaluation (Weeks 10-11)
- Run identical load patterns against (a) baseline HPA and (b) your carbon-aware controller.
- Measure: total pod-hours consumed, estimated cost, estimated carbon (using the intensity data), and latency/error rate under load.
- Build comparison charts (Grafana or a Python notebook with matplotlib) — this comparison *is* your project's main result.

**Deliverable**: a results section with quantified tradeoffs — e.g., "12% carbon reduction with a 3% p95 latency increase."

### Phase 7 — Polish & documentation (Week 12)
- Clean up code, write the README, architecture diagram, and a short "lessons learned" doc.
- Optional stretch goal: deploy once to a real free-tier cloud K8s option (see note below) for a screenshot/demo, then tear it down immediately to avoid charges.

---

## 4. Free-Tier Tooling Summary

| Purpose | Tool | Notes |
|---|---|---|
| Local Kubernetes | k3d or kind | 100% free, no cloud account needed |
| Container registry | GitHub Container Registry (ghcr.io) | Free for public repos |
| Metrics | Prometheus + Grafana (via `kube-prometheus-stack` Helm chart) | Free, open-source, self-hosted in-cluster |
| Load testing | k6 or Locust | Free, open-source |
| Forecasting | Prophet / statsmodels | Free, open-source Python libraries |
| Carbon data | ElectricityMaps or WattTime free tier | Rate-limited but sufficient for a student project |
| Controller language | Go (`client-go`) or Python (`kubernetes` lib) | Both free/open-source |
| CI/CD | GitHub Actions | Free minutes for public repos |
| Diagrams | Excalidraw or draw.io (diagrams.net) | Free, browser-based |
| Documentation | Markdown in-repo (no paid tool needed) | See structure below |

**One caution**: if you do want a real cloud deployment at the end (GKE/EKS/AKS), all three have some form of free trial credit, but none are "free forever" for a running cluster — the control plane or nodes bill continuously. If you go this route, deploy, take your evidence (screenshots, exported dashboards, logs), and **tear the cluster down the same session**. Local k3d/kind is sufficient for the entire evaluation in Phase 6 — a cloud deployment is a nice-to-have demo, not a requirement.

---

## 5. GitHub Repository Structure & Guide

### Recommended directory layout

```
k8s-carbon-aware-autoscaler/
├── README.md
├── LICENSE
├── .gitignore
├── docs/
│   ├── architecture.md
│   ├── adr/                      # Architecture Decision Records
│   │   ├── 0001-choose-k3d-over-minikube.md
│   │   ├── 0002-go-vs-python-for-controller.md
│   │   └── 0003-simulated-cost-signal.md
│   ├── evaluation-results.md
│   └── images/
│       └── architecture-diagram.png
├── sample-workload/
│   ├── Dockerfile
│   ├── main.py                   # or main.go
│   └── requirements.txt
├── forecasting-service/
│   ├── Dockerfile
│   ├── train.py
│   ├── serve.py
│   └── requirements.txt
├── carbon-cost-service/
│   ├── Dockerfile
│   ├── carbon_client.py
│   ├── cost_simulator.py
│   └── requirements.txt
├── controller/
│   ├── main.go                   # (or main.py)
│   ├── go.mod / requirements.txt
│   └── internal/
│       ├── reconciler.go
│       └── policy.go
├── k8s-manifests/
│   ├── namespace.yaml
│   ├── sample-workload-deployment.yaml
│   ├── controller-deployment.yaml
│   ├── prometheus-values.yaml    # Helm values override
│   └── rbac.yaml                 # ServiceAccount/Role for controller
├── load-tests/
│   ├── steady-load.js            # k6 scripts
│   ├── spike-load.js
│   └── daily-cycle.js
├── scripts/
│   ├── setup-cluster.sh
│   ├── deploy-all.sh
│   └── run-evaluation.sh
└── .github/
    └── workflows/
        ├── build-images.yml
        └── lint-test.yml
```

### Why this structure
- **Each service is its own directory with its own `Dockerfile`** — mirrors how real microservice repos are organized, and makes it trivial to build/push each image independently in CI.
- **`docs/adr/`** — Architecture Decision Records are short (half-page) markdown files capturing *why* you made a choice (e.g., "why Go over Python for the controller"). This is a real industry practice and is genuinely impressive in a student project because it shows engineering judgment, not just output.
- **`k8s-manifests/` kept separate from code** — standard practice (separates "what runs" from "what's deployed"), and makes it easy for someone to `kubectl apply -f k8s-manifests/` to reproduce your setup.
- **`scripts/`** — one-command setup/teardown scripts massively lower the barrier for anyone (including a recruiter or professor) to actually run your project.

### README.md — recommended sections
1. **One-paragraph summary** (what it does, why it matters) — put your key result number here (e.g., "reduces estimated carbon emissions by X% with Y% latency tradeoff").
2. **Architecture diagram** (embed the image from `docs/images/`).
3. **Quickstart** — literally the commands to run (`./scripts/setup-cluster.sh && ./scripts/deploy-all.sh`).
4. **Results** — link to `docs/evaluation-results.md`, include one chart inline.
5. **Design decisions** — link to `docs/adr/`.
6. **Limitations** — be upfront that cost data is simulated, carbon API is rate-limited, etc. Being explicit about limitations reads as engineering maturity, not weakness.
7. **Tech stack** table.
8. **License**.

### Git workflow tips
- Use a `.gitignore` covering language-specific artifacts (Python `__pycache__`, Go binaries, `.env` files) — never commit API keys; use a `.env.example` file instead and load real keys via GitHub Actions secrets or local environment variables.
- Commit in logical units per phase (e.g., "Phase 1: add Prometheus/Grafana stack") rather than one giant commit — your commit history becomes a readable log of the project's evolution, which people do actually skim.
- Tag releases at major milestones (`v0.1-baseline-hpa`, `v0.2-controller-mvp`, `v1.0-evaluation-complete`) using GitHub Releases — free, and gives your repo a sense of progression.
- Add a simple GitHub Actions workflow (`lint-test.yml`) that runs linting/basic tests on push — free minutes, and shows CI discipline even without a full test suite.

---

## 6. Suggested Documentation Cadence

You don't need to write documentation only at the end — write it as you go:
- After each phase, add one paragraph to `docs/evaluation-results.md` or an ADR while the reasoning is fresh.
- Use **Excalidraw** (free, exports to PNG/SVG) for the architecture diagram — quick to iterate on as your design evolves.
- Keep a lightweight `CHANGELOG.md` or just rely on Git tags/commit messages — don't over-engineer this part.

This cadence also means that if you run short on time near the deadline, your documentation is already 80% done rather than a last-minute scramble.
