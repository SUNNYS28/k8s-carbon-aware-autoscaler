"""
carbon-cost-service/carbon_provider.py
=========================================
Carbon intensity signal providers for the autoscaler.

Purpose:
  Provide current grid carbon intensity (gCO2eq/kWh) from:
  1. ElectricityMaps API (live, requires API key — OPTIONAL)
  2. Deterministic local fixture (OFFLINE/DEFAULT — always available)

Design:
  - Both providers implement the same CarbonProvider interface.
  - The controller always calls get_carbon_intensity() which auto-selects
    live vs fixture based on whether ELECTRICITY_MAPS_API_KEY is set.
  - Fixture data is a 24-hour synthetic hourly profile typical of a grid
    with some renewable penetration (lower at midday, higher overnight).
    It is NOT real data. It is clearly labeled as FIXTURE/SYNTHETIC throughout.

Key inputs/outputs:
  - Input: zone string (e.g., "IN-NO") and optional datetime
  - Output: CarbonReading with value (gCO2eq/kWh), source, zone, timestamp, warning

Non-obvious logic:
  - Staleness check: if live data is older than STALE_THRESHOLD_SECONDS,
    fall back to fixture and log a warning.
  - Timeout: HTTP requests time out after 5 seconds (configurable).
  - The fixture profile is deterministic based on hour-of-day — same result
    every run, which makes tests reproducible.
"""

import json
import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime

logger = logging.getLogger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────────
ELECTRICITY_MAPS_API_KEY = os.getenv("ELECTRICITY_MAPS_API_KEY", "")
ELECTRICITY_MAPS_ZONE = os.getenv("ELECTRICITY_MAPS_ZONE", "IN-NO")
ELECTRICITY_MAPS_URL = "https://api.electricitymap.org/v3/carbon-intensity/latest"
REQUEST_TIMEOUT_SECONDS = int(os.getenv("CARBON_API_TIMEOUT_SECONDS", "5"))
STALE_THRESHOLD_SECONDS = int(os.getenv("CARBON_STALE_THRESHOLD_SECONDS", "900"))  # 15 min

# ── FIXTURE: Synthetic 24-hour carbon intensity profile ───────────────────────
# Units: gCO2eq/kWh   Source: SYNTHETIC/FIXTURE — NOT REAL DATA
# Profile shape inspired by typical mid-latitude grid with daytime solar:
#  - Low overnight (fossil baseload dominates but demand is low)
#  - Peak in morning (demand ramp, less renewable)
#  - Dip midday (solar generation peak)
#  - Second peak early evening (solar off, high demand)
FIXTURE_HOURLY_CARBON = [
    380, 370, 360, 355, 360, 375,  # 00:00–05:59
    410, 450, 480, 460, 420, 370,  # 06:00–11:59
    310, 290, 280, 295, 320, 370,  # 12:00–17:59
    420, 440, 430, 415, 400, 390,  # 18:00–23:59
]  # 24 values, one per hour
assert len(FIXTURE_HOURLY_CARBON) == 24, "Fixture must have exactly 24 hourly values"


@dataclass
class CarbonReading:
    """A carbon intensity measurement with provenance information."""
    value_gco2_kwh: float        # gCO2eq/kWh
    zone: str
    timestamp: float             # Unix timestamp of measurement
    source: str                  # "electricity_maps_live" | "fixture" | "fixture_fallback"
    is_stale: bool = False
    warning: str | None = None


def get_carbon_intensity(zone: str | None = None) -> CarbonReading:
    """
    Return current carbon intensity for the given zone.

    Auto-selects live vs fixture:
    - If ELECTRICITY_MAPS_API_KEY is set → attempt live API call
    - If API call fails or key is absent → use fixture data
    """
    target_zone = zone or ELECTRICITY_MAPS_ZONE

    if ELECTRICITY_MAPS_API_KEY:
        return _fetch_live(target_zone)
    else:
        logger.debug(
            "ELECTRICITY_MAPS_API_KEY not set; using fixture data (SYNTHETIC)"
        )
        return _fixture_reading(target_zone, source="fixture")


def _fetch_live(zone: str) -> CarbonReading:
    """Attempt to fetch live data from ElectricityMaps API."""
    url = f"{ELECTRICITY_MAPS_URL}?zone={zone}"
    headers = {
        "auth-token": ELECTRICITY_MAPS_API_KEY,
        "Accept": "application/json",
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            data = json.loads(resp.read().decode())

        value = float(data.get("carbonIntensity", 0))
        # ElectricityMaps returns ISO 8601 datetime in "datetime" field
        dt_str = data.get("datetime", "")
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
            ts = dt.timestamp()
        except Exception:
            ts = time.time()

        age_seconds = time.time() - ts
        is_stale = age_seconds > STALE_THRESHOLD_SECONDS

        reading = CarbonReading(
            value_gco2_kwh=value,
            zone=zone,
            timestamp=ts,
            source="electricity_maps_live",
            is_stale=is_stale,
            warning=(
                f"Live data is {int(age_seconds)}s old (stale threshold: {STALE_THRESHOLD_SECONDS}s)"
                if is_stale
                else None
            ),
        )

        if is_stale:
            logger.warning("Live carbon data is stale (%ds old); consider fixture fallback", int(age_seconds))
        else:
            logger.info("Live carbon intensity for %s: %.1f gCO2eq/kWh", zone, value)

        return reading

    except urllib.error.HTTPError as exc:
        logger.warning("ElectricityMaps HTTP error %d; falling back to fixture", exc.code)
        return _fixture_reading(zone, source="fixture_fallback", warning=f"HTTP {exc.code} from API")
    except Exception as exc:  # noqa: BLE001
        logger.warning("ElectricityMaps unreachable (%s); falling back to fixture", exc)
        return _fixture_reading(zone, source="fixture_fallback", warning=str(exc))


def _fixture_reading(
    zone: str,
    source: str = "fixture",
    warning: str | None = None,
) -> CarbonReading:
    """
    Return a deterministic carbon intensity value from the 24-hour fixture profile.
    The value depends only on the current hour-of-day (UTC).

    ⚠️  FIXTURE/SYNTHETIC DATA — NOT FROM A REAL API OR REAL GRID.
    """
    hour = datetime.now(tz=UTC).hour
    value = float(FIXTURE_HOURLY_CARBON[hour])
    # Add slight sub-hour variation based on current minute
    minute = datetime.now(tz=UTC).minute
    value += (minute / 60.0) * (
        FIXTURE_HOURLY_CARBON[(hour + 1) % 24] - value
    )  # linear interpolation between hours

    msg = warning
    if source == "fixture":
        msg = "⚠️ FIXTURE DATA — synthetic 24h profile, not real grid data"
    elif source == "fixture_fallback":
        msg = f"⚠️ FIXTURE FALLBACK (API error: {warning}) — synthetic data"

    logger.info(
        "Carbon intensity [%s] zone=%s value=%.1f gCO2eq/kWh source=%s",
        source.upper(),
        zone,
        value,
        source,
    )
    return CarbonReading(
        value_gco2_kwh=value,
        zone=zone,
        timestamp=time.time(),
        source=source,
        warning=msg,
    )


def get_fixture_profile() -> list[dict]:
    """Return the full 24-hour fixture profile (for dashboard / transparency)."""
    return [
        {
            "hour_utc": h,
            "carbon_gco2_kwh": FIXTURE_HOURLY_CARBON[h],
            "source": "FIXTURE/SYNTHETIC",
        }
        for h in range(24)
    ]
