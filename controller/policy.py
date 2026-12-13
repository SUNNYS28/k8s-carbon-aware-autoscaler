"""
controller/policy.py
=====================
Scaling decision policy for the Cost/Carbon-Aware Kubernetes Autoscaler.

Purpose:
  Given current replica count, current + forecasted load, carbon intensity,
  cost signal, and configured thresholds, compute the desired replica count
  and a structured explanation of the decision.

Design principles:
  1. SAFETY FIRST: Urgent capacity needs are NEVER deferred regardless of
     carbon or cost signals.
  2. COOLDOWN: Prevents rapid oscillation (flapping) — no action during
     the cooldown window after the last scaling event.
  3. DEFER: Non-urgent scale-ups may be deferred when both carbon AND cost
     are above configured thresholds, but only for at most MAX_DEFERRAL_SECONDS.
  4. SCALE DOWN: Only when both current AND forecast are well below threshold,
     and after the cooldown window.
  5. FALLBACK: If forecast or signals fail (None values), the policy uses
     only current observed load — never leaves an urgent workload under-scaled.

Key inputs/outputs:
  - Input: PolicyInput dataclass
  - Output: ScalingDecision dataclass with desired_replicas, action, reason,
            and decision metrics

Non-obvious logic:
  - "Urgent" = current load is already above URGENT_SCALE_UP_THRESHOLD
    (higher than the normal scale-up threshold). Urgency bypasses all deferrals.
  - "Needed replicas" = ceil(current_load / target_utilization) * current_replicas
    (simplified fraction-of-capacity approach, avoids needing pod-level CPU).
  - Deferral expires when last_deferral_time + MAX_DEFERRAL_SECONDS has passed.
  - Carbon AND cost must BOTH be above their thresholds for deferral to apply.
    If only one is elevated, no deferral.
"""

import logging
import math
import time
from dataclasses import dataclass, field
from enum import StrEnum

logger = logging.getLogger(__name__)


class ScalingAction(StrEnum):
    SCALE_UP = "scale_up"
    SCALE_DOWN = "scale_down"
    DEFER = "defer"
    NO_CHANGE = "no_change"
    COOLDOWN = "cooldown"
    URGENT_SCALE_UP = "urgent_scale_up"
    FALLBACK_SCALE_UP = "fallback_scale_up"


@dataclass
class PolicyConfig:
    """All tunable parameters for the scaling policy."""
    min_replicas: int = 1
    max_replicas: int = 10
    scale_up_threshold: float = 0.70       # fraction of capacity → trigger scale-up
    scale_down_threshold: float = 0.30     # fraction of capacity → trigger scale-down
    urgent_threshold: float = 0.90         # fraction → immediate scale-up, no defer
    cooldown_seconds: float = 120.0        # seconds between scaling actions
    max_deferral_seconds: float = 300.0    # max time to defer a non-urgent scale-up
    carbon_defer_threshold: float = 200.0  # gCO2eq/kWh above which defer applies
    cost_defer_threshold: float = 0.08     # $/hr/replica above which defer applies

    def clamp_replicas(self, n: int) -> int:
        return max(self.min_replicas, min(self.max_replicas, n))


@dataclass
class PolicyInput:
    """Snapshot of all signals needed to make a scaling decision."""
    current_replicas: int
    current_load: float              # normalized 0.0–1.0+ (fraction of capacity)
    forecast_load: float | None   # None if forecast service unavailable
    carbon_gco2_kwh: float | None # None if signal unavailable
    cost_usd_per_hr: float | None # None if signal unavailable (SIMULATED)
    last_scale_time: float           # Unix timestamp of last scaling action
    last_deferral_time: float | None = None  # Unix timestamp of first deferral
    # Metadata (for logging)
    carbon_source: str = "unknown"
    cost_source: str = "unknown"
    forecast_method: str = "unknown"
    forecast_warning: str | None = None


@dataclass
class ScalingDecision:
    """Result of a policy evaluation."""
    desired_replicas: int
    action: ScalingAction
    reason: str
    # Metrics for Prometheus and structured logging
    current_replicas: int
    current_load: float
    forecast_load: float | None
    carbon_gco2_kwh: float | None
    cost_usd_per_hr: float | None
    carbon_above_threshold: bool
    cost_above_threshold: bool
    cooldown_remaining_s: float
    deferral_age_s: float
    timestamp: float = field(default_factory=time.time)


def evaluate(inp: PolicyInput, cfg: PolicyConfig) -> ScalingDecision:
    """
    Core policy evaluation. Stateless — all state is in PolicyInput.

    Steps:
      1. Check cooldown → if active, return NO_CHANGE (or COOLDOWN)
      2. Compute needed replicas from current load
      3. Check urgency → if urgent, URGENT_SCALE_UP immediately
      4. Check forecast → if forecast also urgent, URGENT_SCALE_UP
      5. Check carbon/cost for deferral conditions
      6. If non-urgent scale-up needed: defer or execute
      7. Check scale-down
      8. Return NO_CHANGE
    """
    now = time.time()
    cooldown_remaining = max(0.0, cfg.cooldown_seconds - (now - inp.last_scale_time))
    deferral_age = (now - inp.last_deferral_time) if inp.last_deferral_time else 0.0

    carbon_above = (
        inp.carbon_gco2_kwh is not None
        and inp.carbon_gco2_kwh > cfg.carbon_defer_threshold
    )
    cost_above = (
        inp.cost_usd_per_hr is not None
        and inp.cost_usd_per_hr > cfg.cost_defer_threshold
    )

    # Helper: compute needed replicas at a given load fraction
    def needed_replicas(load: float) -> int:
        if load <= 0:
            return cfg.min_replicas
        ratio = load / cfg.scale_up_threshold
        needed = math.ceil(ratio * inp.current_replicas)
        return cfg.clamp_replicas(max(needed, inp.current_replicas if load > cfg.scale_up_threshold else 0))

    # ── 1. Cooldown check ────────────────────────────────────────────────────
    if cooldown_remaining > 0:
        # Even during cooldown, URGENT scale-up is allowed
        if inp.current_load >= cfg.urgent_threshold:
            desired = needed_replicas(inp.current_load)
            if desired > inp.current_replicas:
                return _decision(
                    desired, ScalingAction.URGENT_SCALE_UP,
                    f"URGENT: load {inp.current_load:.0%} >= urgent threshold {cfg.urgent_threshold:.0%}; "
                    f"overriding cooldown ({cooldown_remaining:.0f}s remaining)",
                    inp, cfg, carbon_above, cost_above, cooldown_remaining, deferral_age,
                )
        return _decision(
            inp.current_replicas, ScalingAction.COOLDOWN,
            f"Cooldown active ({cooldown_remaining:.0f}s remaining); no action",
            inp, cfg, carbon_above, cost_above, cooldown_remaining, deferral_age,
        )

    # ── 2. Urgent scale-up (current load) ───────────────────────────────────
    if inp.current_load >= cfg.urgent_threshold:
        desired = needed_replicas(inp.current_load)
        if desired > inp.current_replicas:
            return _decision(
                desired, ScalingAction.URGENT_SCALE_UP,
                f"URGENT SCALE UP: current load {inp.current_load:.0%} >= urgent threshold "
                f"{cfg.urgent_threshold:.0%}. Carbon/cost signals DO NOT defer urgent scaling.",
                inp, cfg, carbon_above, cost_above, cooldown_remaining, deferral_age,
            )

    # ── 3. Urgent scale-up (forecast — if available) ─────────────────────────
    effective_load = inp.current_load
    if inp.forecast_load is not None:
        effective_load = max(inp.current_load, inp.forecast_load)
        if inp.forecast_load >= cfg.urgent_threshold:
            desired = needed_replicas(inp.forecast_load)
            if desired > inp.current_replicas:
                return _decision(
                    desired, ScalingAction.URGENT_SCALE_UP,
                    f"URGENT SCALE UP (forecast): predicted load {inp.forecast_load:.0%} >= "
                    f"urgent threshold {cfg.urgent_threshold:.0%}. Scaling proactively.",
                    inp, cfg, carbon_above, cost_above, cooldown_remaining, deferral_age,
                )
    else:
        # Fallback: use current load when forecast unavailable
        logger.warning("Forecast unavailable; using current load only for decision")

    # ── 4. Non-urgent scale-up ───────────────────────────────────────────────
    if effective_load >= cfg.scale_up_threshold:
        desired = needed_replicas(effective_load)
        if desired > inp.current_replicas:
            # Check deferral: both carbon AND cost above threshold?
            if carbon_above and cost_above:
                if deferral_age < cfg.max_deferral_seconds:
                    return _decision(
                        inp.current_replicas, ScalingAction.DEFER,
                        f"DEFER: load {effective_load:.0%} above scale-up threshold but "
                        f"carbon ({inp.carbon_gco2_kwh:.1f} gCO2/kWh > {cfg.carbon_defer_threshold:.0f}) "
                        f"AND cost (${inp.cost_usd_per_hr:.4f}/hr > ${cfg.cost_defer_threshold:.4f}/hr) "
                        f"both elevated. Deferral age: {deferral_age:.0f}s "
                        f"(max: {cfg.max_deferral_seconds:.0f}s).",
                        inp, cfg, carbon_above, cost_above, cooldown_remaining, deferral_age,
                    )
                else:
                    return _decision(
                        desired, ScalingAction.SCALE_UP,
                        f"SCALE UP (deferred max reached): load {effective_load:.0%} above threshold; "
                        f"deferral expired after {deferral_age:.0f}s (max {cfg.max_deferral_seconds:.0f}s). "
                        f"Carbon/cost still elevated but safety requires scaling now.",
                        inp, cfg, carbon_above, cost_above, cooldown_remaining, deferral_age,
                    )
            else:
                reason_parts = []
                if not carbon_above:
                    carbon_str = f"{inp.carbon_gco2_kwh:.1f}" if inp.carbon_gco2_kwh is not None else "N/A"
                    reason_parts.append(
                        f"carbon {carbon_str} gCO2/kWh <= threshold {cfg.carbon_defer_threshold:.0f}"
                    )
                if not cost_above:
                    cost_str = f"{inp.cost_usd_per_hr:.4f}" if inp.cost_usd_per_hr is not None else "N/A"
                    reason_parts.append(
                        f"cost ${cost_str}/hr <= threshold ${cfg.cost_defer_threshold:.4f}/hr"
                    )
                return _decision(
                    desired, ScalingAction.SCALE_UP,
                    f"SCALE UP: load {effective_load:.0%} above threshold; "
                    f"no deferral (condition not met: {'; '.join(reason_parts)}).",
                    inp, cfg, carbon_above, cost_above, cooldown_remaining, deferral_age,
                )

    # ── 5. Scale down ────────────────────────────────────────────────────────
    # Only if BOTH current AND forecast are below scale-down threshold
    forecast_ok_to_down = (
        inp.forecast_load is None or inp.forecast_load < cfg.scale_down_threshold
    )
    if inp.current_load < cfg.scale_down_threshold and forecast_ok_to_down:
        # Target: 1 fewer replica (conservative step-down)
        desired = cfg.clamp_replicas(inp.current_replicas - 1)
        if desired < inp.current_replicas:
            forecast_str = f"{inp.forecast_load:.0%}" if inp.forecast_load is not None else "N/A"
            return _decision(
                desired, ScalingAction.SCALE_DOWN,
                f"SCALE DOWN: current load {inp.current_load:.0%} (forecast: {forecast_str})"
                f" below scale-down threshold {cfg.scale_down_threshold:.0%}. "
                f"Conservative: reducing by 1 replica.",
                inp, cfg, carbon_above, cost_above, cooldown_remaining, deferral_age,
            )

    # ── 6. No change ─────────────────────────────────────────────────────────
    return _decision(
        inp.current_replicas, ScalingAction.NO_CHANGE,
        f"NO CHANGE: load {inp.current_load:.0%} "
        f"(forecast: {f'{inp.forecast_load:.0%}' if inp.forecast_load is not None else 'N/A'}) "
        f"within normal range [{cfg.scale_down_threshold:.0%}, {cfg.scale_up_threshold:.0%}].",
        inp, cfg, carbon_above, cost_above, cooldown_remaining, deferral_age,
    )


def _decision(
    desired_replicas: int,
    action: ScalingAction,
    reason: str,
    inp: PolicyInput,
    cfg: PolicyConfig,
    carbon_above: bool,
    cost_above: bool,
    cooldown_remaining: float,
    deferral_age: float,
) -> ScalingDecision:
    return ScalingDecision(
        desired_replicas=desired_replicas,
        action=action,
        reason=reason,
        current_replicas=inp.current_replicas,
        current_load=inp.current_load,
        forecast_load=inp.forecast_load,
        carbon_gco2_kwh=inp.carbon_gco2_kwh,
        cost_usd_per_hr=inp.cost_usd_per_hr,
        carbon_above_threshold=carbon_above,
        cost_above_threshold=cost_above,
        cooldown_remaining_s=cooldown_remaining,
        deferral_age_s=deferral_age,
    )
