"""
forecasting-service/prometheus_client_helper.py
================================================
Thin wrapper around the Prometheus HTTP API to fetch time-series data
for use by the forecasting service.

Purpose:
  - Query a Prometheus instance for recent metric values
  - Return a list of (timestamp, value) pairs suitable for forecasting
  - Provide a synthetic fallback when Prometheus is unreachable

Key inputs/outputs:
  - PROMETHEUS_URL environment variable
  - Input: PromQL query string, lookback duration
  - Output: list of float values (values only, timestamps discarded for SES)

Non-obvious logic:
  - Uses the Prometheus range query API (/api/v1/query_range)
  - On connection error, returns synthetic sinusoidal data with a warning
    so the forecaster and controller always have something to work with
"""

import json
import logging
import math
import os
import time
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
REQUEST_TIMEOUT_SECONDS = int(os.getenv("PROMETHEUS_TIMEOUT_SECONDS", "5"))


def fetch_metric_values(
    query: str,
    lookback_minutes: int = 30,
    step_seconds: int = 60,
    prometheus_url: str | None = None,
) -> tuple[list[float], str]:
    """
    Query Prometheus for recent values of `query` over the last `lookback_minutes`.

    Returns
    -------
    (values, data_source)
      values: list of float (ordered oldest → newest)
      data_source: "prometheus" | "synthetic_fallback"
    """
    url = prometheus_url or PROMETHEUS_URL
    end_time = int(time.time())
    start_time = end_time - (lookback_minutes * 60)

    params = urllib.parse.urlencode({
        "query": query,
        "start": start_time,
        "end": end_time,
        "step": step_seconds,
    })
    api_url = f"{url}/api/v1/query_range?{params}"

    try:
        req = urllib.request.Request(api_url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            raw = json.loads(resp.read().decode())

        if raw.get("status") != "success":
            logger.warning("Prometheus returned non-success status: %s", raw.get("status"))
            return _synthetic_fallback(lookback_minutes, step_seconds), "synthetic_fallback"

        results = raw.get("data", {}).get("result", [])
        if not results:
            logger.info("No Prometheus data for query '%s'; using fallback", query)
            return _synthetic_fallback(lookback_minutes, step_seconds), "synthetic_fallback"

        # Flatten all series values (take first series if multiple match)
        series = results[0].get("values", [])
        values = [float(v) for _, v in series if v not in ("NaN", "+Inf", "-Inf")]
        logger.info("Fetched %d data points from Prometheus", len(values))
        return values, "prometheus"

    except Exception as exc:  # noqa: BLE001
        logger.warning("Prometheus unreachable (%s); using synthetic fallback", exc)
        return _synthetic_fallback(lookback_minutes, step_seconds), "synthetic_fallback"


def _synthetic_fallback(lookback_minutes: int, step_seconds: int) -> list[float]:
    """
    Generate a synthetic sinusoidal request-rate pattern.
    Used ONLY when Prometheus is unreachable.
    Values represent requests/second (0–100 range, realistic for demo).
    Clearly labeled as synthetic in logs and API responses.
    """
    n_points = (lookback_minutes * 60) // step_seconds
    now = time.time()
    values = []
    for i in range(n_points):
        t = now - (n_points - i) * step_seconds
        # Daily cycle: peak at hour 14 (UTC), trough at hour 3
        hour_frac = (t % 86400) / 86400.0
        base = 30 + 20 * math.sin(2 * math.pi * (hour_frac - 0.375))
        noise = 5 * math.sin(2 * math.pi * i / 7)  # short-term variation
        values.append(max(0.0, base + noise))
    return values
