"""
carbon-cost-service/serve.py
==============================
FastAPI service exposing carbon intensity and simulated cost signals.

Purpose:
  - Provide a unified HTTP API for the custom controller to query both
    carbon and cost signals in a single service.
  - Support live ElectricityMaps data (when API key present) and fixture fallback.
  - All cost values are clearly labeled SIMULATED.

Endpoints:
  GET /carbon           → current carbon intensity (live or fixture)
  GET /cost             → current simulated cost reading
  GET /signals          → combined carbon + cost in one call (used by controller)
  GET /carbon/profile   → 24-hour fixture carbon profile (transparency)
  GET /cost/profile     → 24-hour simulated cost profile (transparency)
  GET /health           → {"status": "healthy"}
  GET /metrics          → Prometheus metrics
"""

import logging
import os

import uvicorn
from carbon_provider import ELECTRICITY_MAPS_API_KEY, get_carbon_intensity, get_fixture_profile
from cost_provider import get_cost, get_cost_profile_24h
from fastapi import FastAPI, Query
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("carbon-cost-service")

# ── Prometheus metrics ─────────────────────────────────────────────────────────
CARBON_REQUESTS = Counter("carbon_api_requests_total", "Carbon API calls", ["source"])
COST_REQUESTS = Counter("cost_api_requests_total", "Cost API calls")
API_LATENCY = Histogram("signal_request_duration_seconds", "Signal API latency", ["endpoint"])

app = FastAPI(
    title="Carbon & Cost Signal Service",
    description=(
        "Provides carbon intensity and simulated cost signals for the "
        "Cost/Carbon-Aware Kubernetes Autoscaler. "
        "Carbon: live ElectricityMaps or deterministic fixture. "
        "Cost: ⚠️ SIMULATED synthetic curve — not real cloud pricing."
    ),
    version="1.0.0",
)


# ── Response schemas ──────────────────────────────────────────────────────────
class CarbonResponse(BaseModel):
    value_gco2_kwh: float
    zone: str
    timestamp: float
    source: str
    is_stale: bool = False
    warning: str | None = None


class CostResponse(BaseModel):
    value_usd_per_replica_hour: float
    hour_utc: int
    source: str
    note: str


class CombinedSignals(BaseModel):
    carbon: CarbonResponse
    cost: CostResponse
    live_carbon_enabled: bool


# ── Routes ────────────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.get("/ready")
async def ready():
    return {
        "status": "ready",
        "live_carbon_enabled": bool(ELECTRICITY_MAPS_API_KEY),
        "carbon_mode": "live" if ELECTRICITY_MAPS_API_KEY else "fixture",
        "cost_mode": "simulated",
    }


@app.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/carbon", response_model=CarbonResponse)
async def carbon(zone: str | None = Query(default=None)):
    """Get current carbon intensity (live or fixture)."""
    with API_LATENCY.labels(endpoint="/carbon").time():
        reading = get_carbon_intensity(zone=zone)
        CARBON_REQUESTS.labels(source=reading.source).inc()
        return CarbonResponse(
            value_gco2_kwh=reading.value_gco2_kwh,
            zone=reading.zone,
            timestamp=reading.timestamp,
            source=reading.source,
            is_stale=reading.is_stale,
            warning=reading.warning,
        )


@app.get("/cost", response_model=CostResponse)
async def cost():
    """Get current simulated compute cost. ⚠️ SIMULATED — not real cloud pricing."""
    with API_LATENCY.labels(endpoint="/cost").time():
        reading = get_cost()
        COST_REQUESTS.inc()
        return CostResponse(
            value_usd_per_replica_hour=reading.value_usd_per_replica_hour,
            hour_utc=reading.hour_utc,
            source=reading.source,
            note=reading.note,
        )


@app.get("/signals", response_model=CombinedSignals)
async def signals(zone: str | None = Query(default=None)):
    """
    Combined carbon + cost signals in a single call.
    Used by the custom controller to minimize network round-trips.
    """
    with API_LATENCY.labels(endpoint="/signals").time():
        carbon_reading = get_carbon_intensity(zone=zone)
        cost_reading = get_cost()
        CARBON_REQUESTS.labels(source=carbon_reading.source).inc()
        COST_REQUESTS.inc()
        return CombinedSignals(
            carbon=CarbonResponse(
                value_gco2_kwh=carbon_reading.value_gco2_kwh,
                zone=carbon_reading.zone,
                timestamp=carbon_reading.timestamp,
                source=carbon_reading.source,
                is_stale=carbon_reading.is_stale,
                warning=carbon_reading.warning,
            ),
            cost=CostResponse(
                value_usd_per_replica_hour=cost_reading.value_usd_per_replica_hour,
                hour_utc=cost_reading.hour_utc,
                source=cost_reading.source,
                note=cost_reading.note,
            ),
            live_carbon_enabled=bool(ELECTRICITY_MAPS_API_KEY),
        )


@app.get("/carbon/profile")
async def carbon_profile():
    """24-hour synthetic carbon intensity fixture profile (SYNTHETIC DATA)."""
    return {
        "description": "24-hour fixture profile — ⚠️ SYNTHETIC/NOT REAL GRID DATA",
        "profile": get_fixture_profile(),
    }


@app.get("/cost/profile")
async def cost_profile():
    """24-hour simulated cost profile. ⚠️ SIMULATED — not real cloud pricing."""
    return {
        "description": "24-hour simulated cost profile — ⚠️ SIMULATED, not real pricing",
        "base_rate_usd_per_replica_hour": 0.05,
        "profile": get_cost_profile_24h(),
    }


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8002"))
    uvicorn.run("serve:app", host="0.0.0.0", port=port, log_level="info")
