"""
carbon-cost-service/cost_provider.py
======================================
Simulated hourly electricity/compute cost signal for the autoscaler.

Purpose:
  Provide a time-varying cost estimate (simulated $/hour per replica) that the
  custom controller uses to decide whether to defer a non-urgent scaling action.

⚠️  IMPORTANT: ALL VALUES FROM THIS MODULE ARE SIMULATED.
    They do NOT represent real cloud provider pricing.
    They are clearly labeled "SIMULATED" in all outputs, logs, and dashboards.
    The formula mimics typical on-demand pricing patterns but is synthetic.

Design:
  Cost = base_rate * (1 + demand_factor * sin(hour_angle) + peak_multiplier)
  where:
    base_rate     = 0.05 $/hour/replica (configurable via env)
    hour_angle    = 2π * (hour / 24)  — daily pricing cycle
    demand_factor = 0.4               — amplitude of daily variation
    peak_multiplier = 0.0 outside peak hours, 0.2 during 08:00–20:00

  This produces a realistic-looking curve without real data:
    - Overnight (00:00–07:00): ~0.04–0.05 $/hour (cheapest)
    - Morning ramp (07:00–10:00): rising to ~0.07 $/hour
    - Midday (10:00–18:00): ~0.06–0.08 $/hour
    - Evening (18:00–20:00): up to ~0.09 $/hour (most expensive)
    - Night falloff (20:00–23:59): declining back to base

Key inputs/outputs:
  - Input: optional datetime (default = now UTC)
  - Output: CostReading with simulated value, hour, and prominent SIMULATED labels
"""

import logging
import math
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime

logger = logging.getLogger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────────
BASE_COST_PER_REPLICA_HOUR = float(
    os.getenv("SIMULATED_BASE_COST_PER_REPLICA_HOUR", "0.05")
)  # dollars per replica per hour — SIMULATED
DEMAND_FACTOR = 0.40       # amplitude of daily pricing variation
PEAK_MULTIPLIER = 0.20     # extra cost during business hours
PEAK_START_HOUR = 8        # 08:00 UTC
PEAK_END_HOUR = 20         # 20:00 UTC


@dataclass
class CostReading:
    """
    A simulated compute cost reading.

    ⚠️  ALL VALUES ARE SIMULATED — not real cloud pricing.
    """
    value_usd_per_replica_hour: float   # SIMULATED $/hour/replica
    hour_utc: int
    source: str = "simulated_curve"     # Always "simulated_curve"
    note: str = "⚠️ SIMULATED — synthetic pricing curve, not real cloud cost"
    timestamp: float = 0.0

    def __post_init__(self):
        if self.timestamp == 0.0:
            self.timestamp = time.time()


def get_cost(at: datetime | None = None) -> CostReading:
    """
    Return the simulated compute cost for the given time (default: now UTC).

    All values are SIMULATED. The formula produces a plausible-looking
    daily pricing cycle without using real cloud provider data.
    """
    now = at or datetime.now(tz=UTC)
    hour = now.hour
    minute = now.minute
    hour_frac = hour + minute / 60.0

    # Daily sinusoidal base: peak cost near hour 14 (2 PM UTC)
    hour_angle = 2 * math.pi * (hour_frac / 24.0)
    sine_component = DEMAND_FACTOR * math.sin(hour_angle - math.pi / 2)

    # Peak hours premium
    peak_component = PEAK_MULTIPLIER if PEAK_START_HOUR <= hour < PEAK_END_HOUR else 0.0

    cost = BASE_COST_PER_REPLICA_HOUR * (1.0 + sine_component + peak_component)
    cost = max(0.01, cost)  # floor at $0.01/hour/replica

    logger.debug(
        "Cost [SIMULATED] hour=%d cost=%.4f $/hr/replica",
        hour,
        cost,
    )

    return CostReading(
        value_usd_per_replica_hour=round(cost, 5),
        hour_utc=hour,
    )


def get_cost_profile_24h() -> list[dict]:
    """
    Return the simulated cost for each hour of a 24-hour period.
    Useful for dashboard display and offline analysis.
    All values are SIMULATED.
    """
    profile = []
    for h in range(24):
        dt = datetime(2024, 1, 1, h, 0, tzinfo=UTC)
        reading = get_cost(at=dt)
        profile.append({
            "hour_utc": h,
            "cost_usd_per_replica_hour_simulated": reading.value_usd_per_replica_hour,
            "source": "SIMULATED",
        })
    return profile
