"""
forecasting-service/serve.py
=============================
FastAPI service wrapping the forecasting logic.

Purpose:
  - Expose a REST API that the custom controller queries for workload predictions.
  - Accept metric observations directly (push mode) OR fetch from Prometheus
    autonomously (pull mode, via PROMETHEUS_URL env var).
  - Return structured JSON with prediction, confidence bounds, accuracy metrics,
    and data source labels.

Key inputs/outputs:
  - POST /predict   → PredictRequest → PredictResponse
  - GET  /health    → {"status": "healthy"}
  - GET  /ready     → {"status": "ready", "statsmodels_available": bool}
  - GET  /accuracy  → accuracy on a synthetic test dataset (for demo/eval)
  - GET  /metrics   → Prometheus metrics

API schema:
  PredictRequest:
    observations: list[float]       # recent metric values (oldest → newest)
    horizon_steps: int (default=1)  # steps ahead to forecast
    evaluate: bool (default=False)  # compute holdout MAE/RMSE
  PredictResponse:
    predicted_value: float
    lower_bound: float
    upper_bound: float
    data_points_used: int
    method: str
    data_source: str
    mae: float | null
    rmse: float | null
    warning: str | null
"""

import logging
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import Response
from forecaster import STATSMODELS_AVAILABLE, compute_accuracy, forecast
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from prometheus_helper import fetch_metric_values
from pydantic import BaseModel, Field, field_validator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("forecasting-service")

# ── Prometheus metrics for the service itself ─────────────────────────────────
PREDICT_COUNT = Counter(
    "forecast_predict_requests_total",
    "Total /predict calls",
    ["method"],
)
PREDICT_LATENCY = Histogram(
    "forecast_predict_duration_seconds",
    "Time spent generating a forecast",
)

# ── Configuration ─────────────────────────────────────────────────────────────
FORECAST_HORIZON_MINUTES = int(os.getenv("FORECAST_HORIZON_MINUTES", "10"))
PROMETHEUS_LOOKBACK_MINUTES = int(os.getenv("PROMETHEUS_LOOKBACK_MINUTES", "30"))
PROMETHEUS_METRIC_QUERY = os.getenv(
    "PROMETHEUS_METRIC_QUERY",
    'sum(rate(http_requests_total{namespace="autoscaler"}[1m]))',
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "Forecasting service starting. statsmodels=%s horizon_minutes=%d",
        STATSMODELS_AVAILABLE,
        FORECAST_HORIZON_MINUTES,
    )
    yield


app = FastAPI(
    title="Workload Forecasting Service",
    description=(
        "Predicts future workload demand using Simple Exponential Smoothing. "
        "Part of the Cost/Carbon-Aware Kubernetes Autoscaler project."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


# ── Request/Response schemas ──────────────────────────────────────────────────
class PredictRequest(BaseModel):
    observations: list[float] = Field(
        default=[],
        description="Ordered metric values (oldest → newest). If empty, fetch from Prometheus.",
        max_length=10000,
    )
    horizon_steps: int = Field(
        default=1,
        ge=1,
        le=60,
        description="Steps ahead to forecast (each step = Prometheus scrape interval)",
    )
    evaluate: bool = Field(
        default=False,
        description="If true, compute MAE/RMSE on held-out portion of observations",
    )

    @field_validator("observations")
    @classmethod
    def validate_finite(cls, v: list[float]) -> list[float]:
        import math
        for val in v:
            if not math.isfinite(val):
                raise ValueError("All observations must be finite numbers")
        return v


class PredictResponse(BaseModel):
    predicted_value: float
    lower_bound: float
    upper_bound: float
    data_points_used: int
    method: str
    data_source: str
    mae: float | None = None
    rmse: float | None = None
    warning: str | None = None
    horizon_steps: int


# ── Routes ────────────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.get("/ready")
async def ready():
    return {
        "status": "ready",
        "statsmodels_available": STATSMODELS_AVAILABLE,
    }


@app.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/predict", response_model=PredictResponse)
async def predict(request: PredictRequest):
    """
    Generate a workload forecast.

    If `observations` is empty, the service automatically queries Prometheus
    for recent metric data using the PROMETHEUS_METRIC_QUERY env var.
    """
    with PREDICT_LATENCY.time():
        observations = request.observations
        data_source = "provided"

        if not observations:
            observations, data_source = fetch_metric_values(
                query=PROMETHEUS_METRIC_QUERY,
                lookback_minutes=PROMETHEUS_LOOKBACK_MINUTES,
            )

        result = forecast(
            observations=observations,
            horizon_steps=request.horizon_steps,
            evaluate=request.evaluate,
        )
        PREDICT_COUNT.labels(method=result.method).inc()

        logger.info(
            "Forecast: method=%s predicted=%.3f data_points=%d warning=%s",
            result.method,
            result.predicted_value,
            result.data_points_used,
            result.warning,
        )

        return PredictResponse(
            predicted_value=result.predicted_value,
            lower_bound=result.lower_bound,
            upper_bound=result.upper_bound,
            data_points_used=result.data_points_used,
            method=result.method,
            data_source=data_source if result.data_source == "prometheus" else result.data_source or data_source,
            mae=result.mae,
            rmse=result.rmse,
            warning=result.warning,
            horizon_steps=request.horizon_steps,
        )


@app.get("/accuracy")
async def accuracy_demo():
    """
    Evaluate forecast accuracy on a synthetic sinusoidal dataset.
    This demonstrates the evaluation methodology; data is synthetic/deterministic.
    Returns MAE and RMSE as a demonstration — not from real production traffic.
    """
    import math
    import random
    random.seed(42)
    n = 100
    # Synthetic: daily sine wave + noise
    actuals = [
        30 + 20 * math.sin(2 * math.pi * i / 24) + random.gauss(0, 3)
        for i in range(n)
    ]
    # SES forecast on training, evaluate on last 20%
    result = forecast(actuals[:80], horizon_steps=1, evaluate=True, holdout_fraction=0.2)

    # Also compute rolling one-step-ahead on full series for chart data
    preds = []
    for i in range(20, n):
        r = forecast(actuals[max(0, i - 30):i], horizon_steps=1)
        preds.append(r.predicted_value)

    acc = compute_accuracy(actuals[20:], preds)

    return {
        "description": "Accuracy on synthetic sinusoidal dataset (SYNTHETIC DATA — not real traffic)",
        "data_source": "synthetic",
        "n_train": 80,
        "n_test": 20,
        "mae_from_fit": result.mae,
        "rmse_from_fit": result.rmse,
        "mae_rolling": round(acc["mae"], 4),
        "rmse_rolling": round(acc["rmse"], 4),
        "method": result.method,
        "statsmodels_available": STATSMODELS_AVAILABLE,
    }


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8001"))
    uvicorn.run("serve:app", host="0.0.0.0", port=port, log_level="info")
