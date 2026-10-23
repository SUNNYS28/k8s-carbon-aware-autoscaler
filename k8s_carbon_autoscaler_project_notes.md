# Cost/Carbon-Aware Kubernetes Autoscaler — Project Notes

This file is a beginner-friendly companion to the original project roadmap. Update it after implementation so it reflects the final code, measurements, and limitations.

## 1. What problem does the project solve?

Kubernetes' Horizontal Pod Autoscaler (HPA) commonly adjusts the number of running Pods based on current metrics such as CPU utilization. It is useful, but the basic HPA does not normally plan around workload that is about to arrive, grid electricity carbon intensity, or a project's own cost signal.

This project experiments with a custom scaling controller that considers three things together:

- **Demand:** How busy the application is now and how busy it is likely to become soon.
- **Carbon intensity:** How carbon-intensive the electricity supply is at a given time/region. If live data is unavailable, the demo can use clearly labelled sample data.
- **Cost signal:** A time-varying cost estimate. For a safe local student demo, this can be simulated rather than connected to a billable cloud account.

The aim is not to promise that cost and emissions will always fall. The aim is to measure trade-offs and show when an informed scaling policy changes decisions compared with a baseline HPA.

## 2. Main components

| Component | Plain-English purpose |
|---|---|
| Sample workload | A small web app that receives requests and exposes basic operational metrics. |
| Kubernetes Deployment | Keeps the requested number of application Pods running. |
| Baseline HPA | Standard scaling strategy used as the comparison point. |
| Prometheus | Collects time-series metrics such as request rate, CPU usage, and latency. |
| Forecasting service | Uses recent measurements to estimate near-future demand. |
| Carbon signal provider | Supplies carbon-intensity data from an API or a labelled local fixture. |
| Cost signal provider | Supplies simulated hourly cost estimates. |
| Custom controller | Combines the inputs and requests a replica-count change through the Kubernetes API. |
| Grafana | Displays metrics and comparison charts. |
| Load tests/evaluation | Sends repeatable traffic and measures behavior for both scaling strategies. |

## 3. How one scaling decision should happen

1. The sample app receives traffic and exposes measurements.
2. Prometheus collects measurements over time.
3. The forecasting service reads recent history and predicts demand a short time ahead.
4. The carbon and cost providers return the current signal values and their data source/status.
5. The custom controller checks current pressure, forecast demand, configured thresholds, carbon/cost conditions, replica limits, and cooldowns.
6. If more capacity is urgently needed, it scales immediately. Carbon/cost preferences must not override an urgent performance or availability need.
7. If the change is non-urgent and sufficient safe headroom exists, the controller may defer or adjust a decision within configured limits.
8. The controller records why it made the decision. Prometheus/Grafana and the evaluation scripts help compare behavior with the baseline HPA.

**Important:** The HPA and custom controller must not compete to control the same Deployment at the same time. Evaluation should use separate equivalent workloads or a carefully controlled sequential experiment.

## 4. Important terms

- **Cluster:** The Kubernetes environment running the application.
- **Pod:** The smallest common deployable unit in Kubernetes; it contains one or more containers.
- **Deployment:** A Kubernetes resource that maintains a desired number of application replicas.
- **Replica:** One running copy of the application workload.
- **Autoscaling:** Changing the number of replicas in response to workload or policy.
- **Controller / reconciliation loop:** A process that repeatedly compares actual state with desired state and takes actions to move the system toward the desired state.
- **Metric:** A numeric measurement observed over time, such as request rate, CPU, or latency.
- **Time-series forecast:** An estimate of future values based on previously observed values.
- **Carbon intensity:** A measure of greenhouse-gas emissions associated with a unit of electricity, commonly expressed as grams of CO₂-equivalent per kWh. Check the chosen API's units before calculating.
- **p95 latency:** The latency value at or below which 95% of measured requests completed. It helps capture slow experiences that an average can hide.
- **MAE:** Mean Absolute Error; the average absolute difference between predicted and observed values.
- **RMSE:** Root Mean Squared Error; an error measure that penalizes larger prediction errors more strongly.
- **RBAC:** Kubernetes role-based access control; it restricts what a service account is allowed to do.
- **HPA:** Kubernetes' Horizontal Pod Autoscaler.
- **k3d / kind:** Tools that run lightweight Kubernetes clusters using containers on a local machine.
- **Prometheus:** A system that collects and stores metrics.
- **Grafana:** A tool for turning metrics into dashboards and charts.

## 5. How the project should be evaluated

Use identical or demonstrably equivalent load patterns and fair initial conditions. Record at least:

- Throughput, request errors, and latency (including p95 if available).
- Replica count and total replica-time/pod-hours.
- Forecast MAE and RMSE against held-out or repeatable test data.
- Estimated cost and carbon, with formulas and source data identified.
- The number and reason for deferred decisions and urgent scale-ups.

Use honest labels:

- **Measured:** Directly obtained from an actual run.
- **Estimated:** Calculated from measured activity and a documented model.
- **Simulated:** Generated by a controlled synthetic input, such as hourly cost values.
- **Unverified:** Not executed successfully in the available environment.

A lower estimated cost or carbon value is not automatically a success if latency or error rates become unacceptable. Report the trade-off, not just a single savings number.

## 6. Local-first safety

The intended demo should run on a laptop using a local Kubernetes cluster. Avoid paid cloud clusters by default. Do not put API credentials in source control. If no carbon API key is available, use a deterministic local fixture and state that clearly. Tear down local test resources after the demo when they are no longer needed.

## 7. Questions to be able to explain

1. Why might a forecast be useful if Kubernetes already measures CPU?
2. Why should carbon or cost never delay urgent scaling?
3. How does the custom controller differ from HPA?
4. Why must HPA and the custom controller not manage the same Deployment simultaneously?
5. How are cost savings and carbon changes estimated, and what assumptions affect them?
6. Why measure p95 latency and error rate instead of looking only at replica counts?
7. What happens when the forecast or external carbon API fails?
8. What is the difference between measured, estimated, simulated, and unverified results?

## 8. Documentation maintenance rule

The source code and actual test results are authoritative. After implementation, revise these notes if the chosen architecture, component names, commands, forecast method, API provider, or evaluation formula differs from this initial description. Never leave documentation claiming a feature works if it has not been verified.
