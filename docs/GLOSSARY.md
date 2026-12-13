# Glossary: Plain-English Definitions

## Kubernetes Terms

**Cluster**
A Kubernetes cluster is the complete computing environment: one or more machines (nodes) running the Kubernetes software, managed together. In this project, we use a local cluster created by k3d on your laptop.

**Node**
A single machine (physical or virtual) in the cluster. Kubernetes spreads your workloads across nodes. Our k3d cluster has 3 nodes (1 server + 2 agents).

**Pod**
The smallest deployable unit in Kubernetes. A Pod contains one or more containers that share a network and storage. Think of it as "one running instance of your app."

**Container**
A lightweight, isolated process package. Like a mini-virtual-machine but much faster to start. Docker is the most common container runtime.

**Deployment**
A Kubernetes resource that says "keep N copies of this Pod running." If a Pod crashes, the Deployment automatically starts a replacement. This project manages Deployments via the custom controller.

**Replica**
One running copy of the workload. "3 replicas" = 3 identical Pods running the same application. More replicas = more capacity to handle requests.

**Service**
A stable network address for a group of Pods. Even as Pods come and go (due to scaling), the Service provides a consistent hostname and port.

**Namespace**
A virtual partition within a Kubernetes cluster. Resources in different namespaces are isolated from each other. This project uses:
- `autoscaler` — workload managed by the custom controller
- `autoscaler-baseline` — workload managed by the HPA
- `monitoring` — Prometheus and Grafana
- `kube-system` — Kubernetes internal components

**RBAC (Role-Based Access Control)**
A Kubernetes security mechanism that controls what actions (get, list, watch, patch) a service account is allowed to perform on which resources. The custom controller only has permission to read and patch Deployments — nothing else.

**ServiceAccount**
An identity for a Pod within the cluster. Unlike human users, ServiceAccounts are used by applications to authenticate to the Kubernetes API.

---

## Autoscaling Terms

**HPA (Horizontal Pod Autoscaler)**
The built-in Kubernetes autoscaler. It adjusts replica counts based on metrics like CPU utilization. "Horizontal" means adding/removing Pods (as opposed to "vertical" = giving more CPU/memory to existing Pods).

**Custom Controller / Reconciliation Loop**
A program that continuously:
1. Reads the current state (how many replicas are running, what the metrics show)
2. Computes the desired state (how many replicas should be running)
3. Takes action to make them match (patch the Deployment)

This loop repeats every ~60 seconds. It is "reconciling" actual state with desired state.

**Scale Up**
Increasing the number of replicas (adding more Pods) to handle more load.

**Scale Down**
Decreasing the number of replicas (removing Pods) when load is low, to save resources.

**Cooldown Window**
A waiting period between scaling actions. After scaling up or down, the controller waits (default: 120 seconds) before taking another action. This prevents rapid oscillation ("flapping").

**Flapping**
When a controller scales up, then immediately scales down, then up again — oscillating rapidly. Cooldown windows prevent this.

**Deferral**
Temporarily delaying a non-urgent scaling action because conditions (high carbon intensity AND high cost) make it preferable to wait. Deferrals always have a maximum time limit.

**Urgent Scaling**
Scaling that happens immediately regardless of cooldown or deferral conditions. Triggered when current load or forecast load exceeds the urgent threshold (default: 90% of capacity). Safety-critical.

---

## Observability Terms

**Prometheus**
An open-source system for collecting and storing time-series metrics. Applications expose a `/metrics` endpoint; Prometheus "scrapes" it on a schedule (every 15 seconds here).

**PromQL**
Prometheus Query Language. Used to compute derived metrics like rates, averages, and percentiles from raw counters. Example: `rate(http_requests_total[2m])` gives requests-per-second averaged over 2 minutes.

**Grafana**
A visualization tool that reads from Prometheus and displays metrics as charts, gauges, and dashboards.

**Scraping**
Prometheus's method of collecting metrics — it actively fetches the `/metrics` endpoint from each target.

**Time-Series**
A sequence of values collected over time (e.g., CPU utilization sampled every 15 seconds). Prometheus stores all metrics as time-series.

**Metric**
A numeric measurement about the system — CPU utilization, request count, latency, replica count, etc.

**Counter**
A metric that only ever increases (e.g., `http_requests_total`). To get a rate, use `rate()` in PromQL.

**Gauge**
A metric that can go up or down (e.g., current replica count, current load fraction).

**Histogram**
A metric that samples values into buckets and counts how many fall in each range. Used for latency — enables computing percentiles.

**p95 Latency (95th Percentile Latency)**
The latency value below which 95% of requests completed. If p95 = 200ms, then 95% of requests took less than 200ms. Better than average because it captures the "slow tail" of your traffic.

---

## Forecasting Terms

**Time-Series Forecast**
Predicting future values based on past observations. Here we predict request rate 10 minutes ahead.

**Simple Exponential Smoothing (SES)**
A forecasting method where recent observations get more weight than older ones. The "smoothing factor" (alpha) controls how quickly it adapts to changes. Higher alpha = adapts faster but more noisy.

**Alpha (α) parameter**
In SES: weight given to the most recent observation. alpha=0.0 means ignore new data entirely; alpha=1.0 means use only the latest value. Typically auto-optimized to be around 0.1–0.5.

**MAE (Mean Absolute Error)**
Average absolute difference between predictions and actual values. If MAE=2.0 and your values are around 10, that's 20% error. Lower is better.

**RMSE (Root Mean Squared Error)**
Like MAE but squares the errors first (penalizes large mistakes more). RMSE >= MAE always. If RMSE >> MAE, you have some large individual errors.

**Holdout Evaluation**
Testing forecast accuracy by "holding out" a portion of historical data, fitting the model on the rest, and measuring prediction error on the held-out set. Gives an honest error estimate.

---

## Carbon and Cost Terms

**Carbon Intensity**
How much CO₂-equivalent is emitted per unit of electricity generated, measured in grams per kilowatt-hour (gCO2eq/kWh). A value of 300 gCO2/kWh means generating 1 kWh of electricity emits 300g of CO₂-equivalent.

**gCO2eq/kWh**
Grams of CO₂-equivalent per kilowatt-hour. The standard unit for carbon intensity.

**Carbon Fixture / Synthetic Profile**
This project's offline carbon data source. A 24-hour pattern where carbon intensity varies by time of day (lower at midday due to solar, higher in evening). **NOT real data from any grid.** Always labeled FIXTURE/SYNTHETIC.

**ElectricityMaps API**
A real external API that provides current and historical carbon intensity data by grid zone. Optional in this project — requires an API key from electricitymaps.com.

**Simulated Cost Curve**
A synthetic cost model using a sinusoidal pattern over 24 hours (higher during peak hours, lower overnight). **NOT real cloud pricing.** Always labeled SIMULATED.

**Pod-Hours**
A measure of compute usage: average replica count × time in hours. Like "person-hours" for computing resources.

**Estimated Carbon**
Carbon calculated from pod-hours × assumed watts per replica × carbon intensity. The result is **ESTIMATED** from **SYNTHETIC** input data — not a real measurement.

**Estimated Cost**
Cost calculated from pod-hours × simulated cost per replica-hour. **ESTIMATED** from **SIMULATED** input data.

---

## Infrastructure Terms

**k3d**
A lightweight tool that runs a full Kubernetes cluster inside Docker containers. Ideal for local development — creates a real k3s cluster without VMs or cloud accounts.

**k3s**
A lightweight Kubernetes distribution optimized for resource-constrained environments (edge, IoT, dev). k3d runs k3s in Docker.

**kind**
An alternative to k3d — "Kubernetes IN Docker." Similar concept. This project uses k3d because it was already available.

**Helm**
Kubernetes's package manager. Allows installing complex applications (like kube-prometheus-stack) with a single command, with configurable values.

**kube-prometheus-stack**
A Helm chart that installs Prometheus, Grafana, Alertmanager, and all necessary configuration in one step.

**metrics-server**
A Kubernetes add-on that collects resource usage (CPU, memory) from nodes and exposes it via the Kubernetes API. Required for the HPA to work.

**Traefik**
A reverse proxy/load balancer that k3d installs by default. Not directly used in this project.

**Dockerfile**
Instructions for building a Docker image: what base image to use, what code to copy in, what command to run.

**YAML**
The file format used for Kubernetes manifests. Human-readable key-value structured data.

---

## Tools Terms

**k6**
An open-source load testing tool. Scripts are written in JavaScript. Simulates many simultaneous users making HTTP requests.

**VU (Virtual User)**
One simulated user in a k6 load test. 50 VUs = 50 concurrent users making requests.

**pytest**
Python's standard testing framework. Runs all functions starting with `test_` and reports pass/fail.

**ruff**
An extremely fast Python linter and code formatter. Checks for bugs, style issues, and import problems.

**port-forward**
`kubectl port-forward` creates a tunnel from your laptop's local port to a port inside the Kubernetes cluster, allowing you to access cluster services from your browser or curl.
