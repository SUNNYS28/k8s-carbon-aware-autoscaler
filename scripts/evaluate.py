#!/usr/bin/env python3
"""
scripts/evaluate.py
===================
Evaluation script for the Cost/Carbon-Aware Kubernetes Autoscaler.

Purpose:
  - Queries Prometheus for metrics from both autoscaler and autoscaler-baseline
    namespaces after load tests have been run.
  - Computes comparison metrics: request throughput, latency, error rate,
    replica-time (pod-hours), estimated carbon, estimated cost.
  - Generates CSV output and matplotlib comparison charts.
  - Saves results to results/ directory.

Usage:
  python3 scripts/evaluate.py [--prometheus-url URL] [--output-dir DIR]
  python3 scripts/evaluate.py --dry-run   (generates synthetic example output)

IMPORTANT: All carbon and cost estimates are derived from:
  - Actual Prometheus metrics (replica count × time = pod-hours)
  - Carbon fixture data (SYNTHETIC — not real grid data)
  - Simulated cost curve (SIMULATED — not real cloud pricing)
  All estimates are labeled accordingly in output files and charts.

Formulas:
  pod_hours = avg_replicas × duration_hours
  carbon_gco2 = pod_hours × watts_per_replica × carbon_gco2_kwh / 1000
    where watts_per_replica = 10W (assumed; configurable)
    and carbon_gco2_kwh from fixture (SYNTHETIC)
  cost_usd = pod_hours × cost_per_replica_hour (SIMULATED)
"""

import argparse
import csv
import json
import os
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

# ── Default values ─────────────────────────────────────────────────────────────
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
OUTPUT_DIR = Path(os.getenv("EVALUATION_OUTPUT_DIR", "results"))
WATTS_PER_REPLICA = float(os.getenv("WATTS_PER_REPLICA", "10"))  # assumed
CARBON_GRAMS_PER_KWH = 300.0  # SYNTHETIC fixture midpoint gCO2eq/kWh
COST_PER_REPLICA_HOUR_SIMULATED = 0.05  # SIMULATED $/hr/replica


def query_prometheus(
    promql: str,
    url: str = PROMETHEUS_URL,
    eval_time: float | None = None,
) -> float | None:
    """Query Prometheus instant query (optionally at a specific Unix timestamp); return float or None."""
    query_params: dict[str, str | float] = {"query": promql}
    if eval_time is not None:
        query_params["time"] = eval_time
    params = urllib.parse.urlencode(query_params)
    api_url = f"{url}/api/v1/query?{params}"
    try:
        req = urllib.request.Request(api_url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        results = data.get("data", {}).get("result", [])
        if results:
            return float(results[0]["value"][1])
    except Exception as exc:
        print(f"[WARN] Prometheus query failed '{promql[:60]}...': {exc}")
    return None


def gather_namespace_metrics(
    namespace: str,
    url: str,
    duration_hours: float = 1.0,
    eval_time: float | None = None,
    carbon_gco2_kwh: float = CARBON_GRAMS_PER_KWH,
    cost_usd_per_hr: float = COST_PER_REPLICA_HOUR_SIMULATED,
) -> dict:
    """Gather key metrics for a given namespace."""
    print(f"\nGathering metrics for namespace: {namespace}")
    metrics = {
        "namespace": namespace,
        "duration_hours": duration_hours,
        "collected_at_utc": datetime.fromtimestamp(eval_time, tz=UTC).isoformat()
        if eval_time is not None
        else datetime.now(tz=UTC).isoformat(),
    }

    window_mins = max(1, int(round(duration_hours * 60)))
    app_filter = f'namespace="{namespace}",endpoint!~"/metrics|/health|/ready"'

    # Request rate (avg req/s of actual workload endpoints over the evaluation window)
    rps = query_prometheus(
        f'avg_over_time(sum(rate(http_requests_total{{{app_filter}}}[1m]))[{window_mins}m:])',
        url=url,
        eval_time=eval_time,
    )
    metrics["avg_request_rate_rps"] = round(rps, 3) if rps is not None else None

    # p95 latency of workload endpoints over the evaluation window
    p95 = query_prometheus(
        f'histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket{{{app_filter}}}[{window_mins}m])) by (le))',
        url=url,
        eval_time=eval_time,
    )
    metrics["p95_latency_seconds"] = round(p95, 4) if p95 is not None else None

    # Error rate (0.0 if Prometheus responded with request metrics and zero errors occurred)
    errors = query_prometheus(
        f'sum(rate(http_errors_total{{{app_filter}}}[{window_mins}m]))',
        url=url,
        eval_time=eval_time,
    )
    if errors is not None:
        metrics["error_rate_rps"] = round(errors, 5)
    elif rps is not None:
        metrics["error_rate_rps"] = 0.0
    else:
        metrics["error_rate_rps"] = None

    # Average replica count
    avg_replicas = query_prometheus(
        f'avg_over_time(kube_deployment_spec_replicas{{deployment="sample-workload",namespace="{namespace}"}}[{window_mins}m:])',
        url=url,
        eval_time=eval_time,
    )
    metrics["avg_replicas"] = round(avg_replicas, 2) if avg_replicas is not None else None

    # Total pod-hours. Do not invent a replica count when Prometheus has no data.
    pod_hours = (
        metrics["avg_replicas"] * duration_hours
        if metrics["avg_replicas"] is not None
        else None
    )
    metrics["pod_hours"] = round(pod_hours, 4) if pod_hours is not None else None

    # Estimated carbon [SYNTHETIC ESTIMATE]
    metrics["carbon_rate_gco2_kwh_used"] = round(carbon_gco2_kwh, 2)
    if pod_hours is not None:
        kwh = pod_hours * WATTS_PER_REPLICA / 1000.0
        carbon_g = kwh * carbon_gco2_kwh
        metrics["estimated_carbon_gco2_synthetic"] = round(carbon_g, 2)
        metrics["carbon_calculation"] = (
            f"{pod_hours:.4f} pod-hours × {WATTS_PER_REPLICA}W/replica × "
            f"{carbon_gco2_kwh:.1f} gCO2/kWh / 1000 = {carbon_g:.2f} gCO2 "
            f"[SYNTHETIC FIXTURE — not real grid data]"
        )
    else:
        metrics["estimated_carbon_gco2_synthetic"] = None
        metrics["carbon_calculation"] = "Unavailable: average replica metric missing from Prometheus"

    # Estimated cost [SIMULATED]
    metrics["cost_rate_usd_hr_used"] = round(cost_usd_per_hr, 5)
    if pod_hours is not None:
        cost_usd = pod_hours * cost_usd_per_hr
        metrics["estimated_cost_usd_simulated"] = round(cost_usd, 5)
        metrics["cost_calculation"] = (
            f"{pod_hours:.4f} pod-hours × ${cost_usd_per_hr:.5f}/hr/replica "
            f"= ${cost_usd:.5f} [SIMULATED — not real cloud pricing]"
        )
    else:
        metrics["estimated_cost_usd_simulated"] = None
        metrics["cost_calculation"] = "Unavailable: average replica metric missing from Prometheus"

    if rps is not None and avg_replicas is not None:
        metrics["data_source"] = "PROMETHEUS_MEASURED"
    elif any(value is not None for value in (rps, p95, errors, avg_replicas)):
        metrics["data_source"] = "PROMETHEUS_PARTIAL"
    else:
        metrics["data_source"] = "PROMETHEUS_NO_DATA"
    return metrics


def gather_controller_decisions(url: str) -> dict[str, int]:
    """Query Prometheus for cumulative controller decision counts by action."""
    decisions: dict[str, int] = {}
    for action in (
        "scale_up",
        "urgent_scale_up",
        "scale_down",
        "defer",
        "cooldown",
        "no_change",
    ):
        val = query_prometheus(f'sum(controller_decisions_total{{action="{action}"}})', url=url)
        if val is not None:
            decisions[action] = int(round(val))
    return decisions


def generate_synthetic_results() -> tuple[dict, dict]:
    """
    Generate synthetic example results for dry-run mode.
    Clearly labeled as SYNTHETIC/DRY_RUN — not from real cluster runs.
    """
    custom = {
        "namespace": "autoscaler (DRY-RUN / SYNTHETIC)",
        "duration_hours": 1.0,
        "avg_request_rate_rps": 25.3,
        "p95_latency_seconds": 0.085,
        "error_rate_rps": 0.002,
        "avg_replicas": 2.1,
        "pod_hours": 2.1,
        "estimated_carbon_gco2_synthetic": 6.3,
        "estimated_cost_usd_simulated": 0.105,
        "carbon_calculation": "2.1 pod-hours × 10W × 300 gCO2/kWh / 1000 = 6.3 gCO2 [SYNTHETIC]",
        "cost_calculation": "2.1 pod-hours × $0.05/hr = $0.105 [SIMULATED]",
        "data_source": "DRY_RUN_SYNTHETIC — not from real cluster execution",
    }
    baseline = {
        "namespace": "autoscaler-baseline/HPA (DRY-RUN / SYNTHETIC)",
        "duration_hours": 1.0,
        "avg_request_rate_rps": 25.1,
        "p95_latency_seconds": 0.082,
        "error_rate_rps": 0.003,
        "avg_replicas": 2.4,
        "pod_hours": 2.4,
        "estimated_carbon_gco2_synthetic": 7.2,
        "estimated_cost_usd_simulated": 0.120,
        "carbon_calculation": "2.4 pod-hours × 10W × 300 gCO2/kWh / 1000 = 7.2 gCO2 [SYNTHETIC]",
        "cost_calculation": "2.4 pod-hours × $0.05/hr = $0.120 [SIMULATED]",
        "data_source": "DRY_RUN_SYNTHETIC — not from real cluster execution",
    }
    return custom, baseline


def write_csv(results: list[dict], path: Path) -> None:
    if not results:
        return
    keys = list(results[0].keys())
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(results)
    print(f"CSV written: {path}")


def generate_charts(
    custom: dict,
    baseline: dict,
    output_dir: Path,
    chart_name: str = "comparison_chart.png",
) -> None:
    """Generate comparison charts using matplotlib."""
    try:
        import matplotlib
        matplotlib.use("Agg")  # non-interactive backend
        import matplotlib.pyplot as plt

        metrics = [
            ("avg_request_rate_rps", "Avg Request Rate (req/s)", "higher is better"),
            ("p95_latency_seconds", "p95 Latency (s)", "lower is better"),
            ("avg_replicas", "Avg Replicas", "lower = less resource use"),
            ("estimated_carbon_gco2_synthetic", "Estimated Carbon [SYNTHETIC] (gCO2)", "lower is better"),
            ("estimated_cost_usd_simulated", "Estimated Cost [SIMULATED] ($)", "lower is better"),
        ]

        fig, axes = plt.subplots(1, len(metrics), figsize=(18, 5))
        fig.suptitle(
            "Cost/Carbon-Aware Autoscaler vs HPA Baseline\n"
            "⚠️ Carbon and Cost values are SYNTHETIC/SIMULATED — not real measurements",
            fontsize=10,
        )

        colors = ["#2196F3", "#FF5722"]
        labels = ["Custom\nController", "HPA\nBaseline"]

        for ax, (key, title, note) in zip(axes, metrics, strict=False):
            raw_values = [custom.get(key), baseline.get(key)]
            plot_values = [value if value is not None else 0 for value in raw_values]
            bars = ax.bar(labels, plot_values, color=colors, alpha=0.85)
            ax.set_title(f"{title}\n({note})", fontsize=8)
            ax.set_ylabel(title.split("(")[-1].replace(")", ""), fontsize=7)
            for bar, val in zip(bars, raw_values, strict=False):
                label = f"{val:.3f}" if val is not None else "N/A"
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    bar.get_height() * 1.02,
                    label,
                    ha="center",
                    fontsize=7,
                )

        plt.tight_layout()
        chart_path = output_dir / chart_name
        plt.savefig(chart_path, dpi=120, bbox_inches="tight")
        plt.close()
        print(f"Chart saved: {chart_path}")

    except ImportError:
        print("[WARN] matplotlib not available; skipping chart generation")
        print("Install: pip install matplotlib")


def print_summary(custom: dict, baseline: dict, dry_run: bool = False) -> None:
    print("\n" + "=" * 70)
    print("EVALUATION SUMMARY")
    print("=" * 70)
    print(f"{'Metric':<40} {'Custom':>12} {'HPA':>12} {'Diff':>10}")
    print("-" * 70)

    rows = [
        ("Avg Request Rate (req/s)", "avg_request_rate_rps"),
        ("p95 Latency (s)", "p95_latency_seconds"),
        ("Error Rate (req/s)", "error_rate_rps"),
        ("Avg Replicas", "avg_replicas"),
        ("Pod-Hours", "pod_hours"),
        ("Carbon gCO2 [SYNTHETIC]", "estimated_carbon_gco2_synthetic"),
        ("Cost USD [SIMULATED]", "estimated_cost_usd_simulated"),
    ]

    for label, key in rows:
        cv = custom.get(key)
        bv = baseline.get(key)
        if cv is not None and bv is not None and bv != 0:
            diff_pct = ((cv - bv) / bv) * 100
            diff_str = f"{diff_pct:+.1f}%"
        else:
            diff_str = "N/A"
        c_str = f"{cv:.4f}" if cv is not None else "N/A"
        b_str = f"{bv:.4f}" if bv is not None else "N/A"
        print(f"{label:<40} {c_str:>12} {b_str:>12} {diff_str:>10}")

    print("\n⚠️  IMPORTANT LABELS:")
    print("  [SYNTHETIC]: Carbon values computed from synthetic fixture data, not real grid data.")
    print("  [SIMULATED]: Cost values from simulated pricing curve, not real cloud pricing.")
    if dry_run:
        print("  DRY_RUN: All values are synthetic examples, not from real cluster runs.")
    else:
        print("  MEASURED: Replica, request rate, latency, and error values read from Prometheus.")
    print("=" * 70)


def main():
    parser = argparse.ArgumentParser(description="Evaluate autoscaler comparison")
    parser.add_argument("--prometheus-url", default=PROMETHEUS_URL)
    parser.add_argument("--output-dir", default=str(OUTPUT_DIR))
    parser.add_argument("--duration-hours", type=float, default=1.0)
    parser.add_argument("--custom-end-time", type=float, default=None,
                        help="Unix timestamp for end of custom controller test window")
    parser.add_argument("--baseline-end-time", type=float, default=None,
                        help="Unix timestamp for end of HPA baseline test window")
    parser.add_argument("--prefix", default="evaluation_results",
                        help="Output filename prefix for CSV/JSON")
    parser.add_argument("--chart-name", default="comparison_chart.png",
                        help="Output PNG filename")
    parser.add_argument("--dry-run", action="store_true",
                        help="Use synthetic example data (no Prometheus required)")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(exist_ok=True)

    if args.dry_run:
        print("DRY-RUN MODE: Using synthetic example data. Not from real cluster.")
        custom, baseline = generate_synthetic_results()
        controller_decisions = {}
    else:
        window_mins = max(1, int(round(args.duration_hours * 60)))
        live_carbon = query_prometheus(
            f"avg_over_time(controller_carbon_intensity_gco2_kwh[{window_mins}m])",
            url=args.prometheus_url,
            eval_time=args.custom_end_time,
        )
        live_cost = query_prometheus(
            f"avg_over_time(controller_cost_usd_per_replica_hour[{window_mins}m])",
            url=args.prometheus_url,
            eval_time=args.custom_end_time,
        )
        carbon_rate = live_carbon if live_carbon is not None else CARBON_GRAMS_PER_KWH
        cost_rate = live_cost if live_cost is not None else COST_PER_REPLICA_HOUR_SIMULATED

        custom = gather_namespace_metrics(
            "autoscaler",
            args.prometheus_url,
            args.duration_hours,
            eval_time=args.custom_end_time,
            carbon_gco2_kwh=carbon_rate,
            cost_usd_per_hr=cost_rate,
        )
        baseline = gather_namespace_metrics(
            "autoscaler-baseline",
            args.prometheus_url,
            args.duration_hours,
            eval_time=args.baseline_end_time,
            carbon_gco2_kwh=carbon_rate,
            cost_usd_per_hr=cost_rate,
        )
        controller_decisions = gather_controller_decisions(args.prometheus_url)

    print_summary(custom, baseline, dry_run=args.dry_run)
    write_csv([custom, baseline], out_dir / f"{args.prefix}.csv")

    # Write JSON for programmatic access
    combined = {"custom_controller": custom, "hpa_baseline": baseline}
    if controller_decisions:
        combined["controller_decisions"] = controller_decisions
    json_path = out_dir / f"{args.prefix}.json"
    with open(json_path, "w") as f:
        json.dump(combined, f, indent=2)
    print(f"JSON written: {json_path}")

    generate_charts(custom, baseline, out_dir, chart_name=args.chart_name)
    print(f"\nAll results in: {out_dir.resolve()}")


if __name__ == "__main__":
    main()
