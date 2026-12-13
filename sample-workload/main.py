"""
sample-workload/main.py
=======================
A small FastAPI HTTP service used as the target workload for the
Cost/Carbon-Aware Kubernetes Autoscaler project.

Purpose:
  - Serve HTTP requests so the controller has a real workload to scale.
  - Expose Prometheus metrics: request count, latency histogram, error count,
    active requests gauge, and a custom cpu_pressure_ratio gauge.
  - Provide /stress endpoint to simulate CPU load for load testing.
  - Provide /health and /ready endpoints required by Kubernetes probes.

Key inputs/outputs:
  - Env: STRESS_DURATION_MS (int, default 100) — ms of busy-work per /stress call
  - GET /         → {"status": "ok", "message": "..."}
  - GET /health   → {"status": "healthy"}
  - GET /ready    → {"status": "ready"}
  - GET /metrics  → Prometheus text format (via prometheus_client)
  - GET /stress   → runs CPU-bound work, returns {"elapsed_ms": float}
  - GET /pi?n=N   → compute pi to N digits (configurable CPU load)
"""

import math
import os
import time
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Query, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

# ── Prometheus metrics ────────────────────────────────────────────────────────
REQUEST_COUNT = Counter(
    "http_requests_total",
    "Total HTTP requests received",
    ["method", "endpoint", "status_code"],
)

REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["endpoint"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0],
)

ERROR_COUNT = Counter(
    "http_errors_total",
    "Total HTTP error responses (4xx/5xx)",
    ["endpoint"],
)

ACTIVE_REQUESTS = Gauge(
    "http_active_requests",
    "Number of requests currently being processed",
)

CPU_PRESSURE = Gauge(
    "cpu_pressure_ratio",
    "Simulated CPU pressure ratio (0.0–1.0) based on recent stress calls",
)

# ── Configuration ─────────────────────────────────────────────────────────────
STRESS_DURATION_MS = int(os.getenv("STRESS_DURATION_MS", "100"))
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Reset CPU pressure on startup."""
    CPU_PRESSURE.set(0.0)
    yield
    CPU_PRESSURE.set(0.0)


app = FastAPI(
    title="Carbon-Aware Autoscaler Sample Workload",
    description="Test workload for the Cost/Carbon-Aware Kubernetes Autoscaler project.",
    version=APP_VERSION,
    lifespan=lifespan,
)


# ── Middleware: track latency & request count ─────────────────────────────────
@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    endpoint = request.url.path
    ACTIVE_REQUESTS.inc()
    start = time.perf_counter()
    try:
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        status = str(response.status_code)
        REQUEST_COUNT.labels(
            method=request.method,
            endpoint=endpoint,
            status_code=status,
        ).inc()
        REQUEST_LATENCY.labels(endpoint=endpoint).observe(elapsed)
        if response.status_code >= 400:
            ERROR_COUNT.labels(endpoint=endpoint).inc()
        return response
    finally:
        ACTIVE_REQUESTS.dec()


# ── Routes ────────────────────────────────────────────────────────────────────
@app.get("/", tags=["general"])
async def root():
    """Root endpoint — basic liveness indicator."""
    return {
        "status": "ok",
        "message": "Carbon-aware autoscaler sample workload",
        "version": APP_VERSION,
    }


@app.get("/health", tags=["probes"])
async def health():
    """Kubernetes liveness probe."""
    return {"status": "healthy"}


@app.get("/ready", tags=["probes"])
async def ready():
    """Kubernetes readiness probe."""
    return {"status": "ready"}


@app.get("/metrics", tags=["observability"])
async def metrics():
    """Prometheus metrics endpoint."""
    data = generate_latest()
    return Response(content=data, media_type=CONTENT_TYPE_LATEST)


@app.get("/stress", tags=["load"])
async def stress(duration_ms: int = Query(default=None, ge=1, le=30000)):
    """
    Run CPU-bound busy work for the specified duration (ms).
    Used by k6 load tests to simulate actual CPU pressure.

    Query params:
      duration_ms: override the default STRESS_DURATION_MS env var (optional)
    """
    target_ms = duration_ms if duration_ms is not None else STRESS_DURATION_MS
    start = time.perf_counter()
    deadline = start + (target_ms / 1000.0)

    # Busy-loop: compute prime sieve to simulate CPU work
    n = 1000
    while time.perf_counter() < deadline:
        sieve = [True] * n
        for i in range(2, int(math.sqrt(n)) + 1):
            if sieve[i]:
                for j in range(i * i, n, i):
                    sieve[j] = False

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    # Update pressure gauge: decay toward 0.5 on each call (simple exponential)
    current = CPU_PRESSURE._value.get()  # type: ignore
    CPU_PRESSURE.set(current * 0.8 + 0.2)
    return {"elapsed_ms": round(elapsed_ms, 2), "requested_ms": target_ms}


@app.get("/pi", tags=["load"])
async def compute_pi(n: int = Query(default=1000, ge=1, le=100000)):
    """
    Compute pi to n terms using Leibniz series (CPU-bound).
    Alternative load endpoint for varied compute patterns.
    """
    start = time.perf_counter()
    result = sum(((-1) ** k) / (2 * k + 1) for k in range(n)) * 4
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return {
        "pi": round(result, 8),
        "terms": n,
        "elapsed_ms": round(elapsed_ms, 2),
    }


@app.get("/info", tags=["general"])
async def info():
    """Return service configuration info (no secrets)."""
    return {
        "version": APP_VERSION,
        "stress_duration_ms": STRESS_DURATION_MS,
        "endpoints": ["/", "/health", "/ready", "/metrics", "/stress", "/pi", "/info"],
    }


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, log_level="info")
