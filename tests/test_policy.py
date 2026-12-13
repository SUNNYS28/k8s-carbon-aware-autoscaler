"""
tests/test_policy.py
=====================
Unit tests for the scaling policy (controller/policy.py).

Tests cover:
- Urgent scale-up (never deferred, overrides cooldown)
- Normal scale-up (no deferral when signals are low)
- Deferral when carbon AND cost both elevated (non-urgent)
- No deferral when only one signal is elevated
- Deferral expiry → scale-up after max_deferral_seconds
- Cooldown prevents action (except urgent)
- Scale-down when load is below threshold
- Fallback when forecast is None
- Replica clamping to min/max
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'controller'))

from policy import PolicyConfig, PolicyInput, ScalingAction, evaluate


# ── Fixtures ──────────────────────────────────────────────────────────────────
def make_cfg(**overrides) -> PolicyConfig:
    defaults = dict(
        min_replicas=1,
        max_replicas=10,
        scale_up_threshold=0.70,
        scale_down_threshold=0.30,
        urgent_threshold=0.90,
        cooldown_seconds=120.0,
        max_deferral_seconds=300.0,
        carbon_defer_threshold=200.0,
        cost_defer_threshold=0.08,
    )
    defaults.update(overrides)
    return PolicyConfig(**defaults)


def make_inp(**overrides) -> PolicyInput:
    defaults = dict(
        current_replicas=2,
        current_load=0.50,
        forecast_load=0.50,
        carbon_gco2_kwh=100.0,   # below carbon threshold
        cost_usd_per_hr=0.04,    # below cost threshold
        last_scale_time=0.0,     # scaled long ago → no cooldown
        last_deferral_time=None,
        carbon_source="fixture",
        cost_source="simulated_curve",
        forecast_method="ses",
        forecast_warning=None,
    )
    defaults.update(overrides)
    return PolicyInput(**defaults)


# ── Urgent scaling ────────────────────────────────────────────────────────────
class TestUrgentScaleUp:
    def test_urgent_scale_up_when_load_exceeds_urgent_threshold(self):
        inp = make_inp(current_load=0.95, forecast_load=0.95)
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.URGENT_SCALE_UP
        assert decision.desired_replicas > inp.current_replicas

    def test_urgent_scale_up_overrides_cooldown(self):
        """Urgent scaling must happen even during cooldown."""
        inp = make_inp(
            current_load=0.95,
            forecast_load=0.95,
            last_scale_time=time.time(),  # scaled just now → cooldown active
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.URGENT_SCALE_UP

    def test_urgent_scale_up_not_deferred_when_signals_high(self):
        """High carbon AND cost must NOT prevent urgent scaling."""
        inp = make_inp(
            current_load=0.95,
            forecast_load=0.95,
            carbon_gco2_kwh=500.0,  # very high carbon
            cost_usd_per_hr=0.20,   # very high cost
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.URGENT_SCALE_UP

    def test_forecast_urgency_triggers_scale_up(self):
        """Urgent forecast (even if current load is normal) → scale up."""
        inp = make_inp(current_load=0.50, forecast_load=0.95)
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.URGENT_SCALE_UP


# ── Normal scale-up ───────────────────────────────────────────────────────────
class TestNormalScaleUp:
    def test_scale_up_when_load_exceeds_threshold(self):
        inp = make_inp(
            current_load=0.80,
            forecast_load=0.80,
            carbon_gco2_kwh=100.0,  # low carbon
            cost_usd_per_hr=0.04,   # low cost
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.SCALE_UP
        assert decision.desired_replicas > inp.current_replicas

    def test_scale_up_not_deferred_when_only_carbon_high(self):
        """High carbon alone should NOT trigger deferral."""
        inp = make_inp(
            current_load=0.80,
            carbon_gco2_kwh=400.0,  # high carbon
            cost_usd_per_hr=0.02,   # low cost
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.SCALE_UP

    def test_scale_up_not_deferred_when_only_cost_high(self):
        """High cost alone should NOT trigger deferral."""
        inp = make_inp(
            current_load=0.80,
            carbon_gco2_kwh=100.0,  # low carbon
            cost_usd_per_hr=0.20,   # high cost
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.SCALE_UP


# ── Deferral ──────────────────────────────────────────────────────────────────
class TestDeferral:
    def test_deferred_when_both_signals_high(self):
        """Non-urgent scale-up deferred when BOTH carbon AND cost are elevated."""
        inp = make_inp(
            current_load=0.80,
            forecast_load=0.80,
            carbon_gco2_kwh=400.0,  # above 200 threshold
            cost_usd_per_hr=0.15,   # above 0.08 threshold
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.DEFER
        assert decision.desired_replicas == inp.current_replicas

    def test_deferral_expires_after_max_seconds(self):
        """After max deferral time, scale-up must happen even with high signals."""
        past_time = time.time() - 400.0  # 400s ago > max_deferral_seconds=300
        inp = make_inp(
            current_load=0.80,
            forecast_load=0.80,
            carbon_gco2_kwh=400.0,
            cost_usd_per_hr=0.15,
            last_deferral_time=past_time,
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.SCALE_UP
        assert decision.desired_replicas > inp.current_replicas

    def test_deferral_within_max_does_not_scale(self):
        """Within max deferral window, non-urgent action stays deferred."""
        recent_time = time.time() - 100.0  # 100s ago < max_deferral_seconds=300
        inp = make_inp(
            current_load=0.80,
            forecast_load=0.80,
            carbon_gco2_kwh=400.0,
            cost_usd_per_hr=0.15,
            last_deferral_time=recent_time,
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.DEFER


# ── Cooldown ──────────────────────────────────────────────────────────────────
class TestCooldown:
    def test_cooldown_prevents_non_urgent_action(self):
        inp = make_inp(
            current_load=0.80,
            last_scale_time=time.time() - 10.0,  # scaled 10s ago; cooldown=120s
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.COOLDOWN

    def test_no_cooldown_when_expired(self):
        inp = make_inp(
            current_load=0.80,
            last_scale_time=time.time() - 200.0,  # scaled 200s ago; cooldown=120s
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action != ScalingAction.COOLDOWN


# ── Scale-down ────────────────────────────────────────────────────────────────
class TestScaleDown:
    def test_scale_down_when_both_low(self):
        inp = make_inp(
            current_replicas=5,
            current_load=0.20,
            forecast_load=0.15,
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.SCALE_DOWN
        assert decision.desired_replicas < inp.current_replicas

    def test_no_scale_down_when_forecast_high(self):
        """Should NOT scale down if forecast predicts higher load."""
        inp = make_inp(
            current_replicas=5,
            current_load=0.20,
            forecast_load=0.60,  # forecast is normal
        )
        decision = evaluate(inp, make_cfg())
        assert decision.action != ScalingAction.SCALE_DOWN

    def test_no_scale_down_below_min_replicas(self):
        inp = make_inp(
            current_replicas=1,  # already at min
            current_load=0.10,
            forecast_load=0.10,
        )
        decision = evaluate(inp, make_cfg())
        assert decision.desired_replicas >= 1


# ── Fallback (no forecast) ────────────────────────────────────────────────────
class TestForecastFallback:
    def test_no_forecast_still_scales_urgently(self):
        """Even without forecast, urgent current load → urgent scale-up."""
        inp = make_inp(current_load=0.95, forecast_load=None)
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.URGENT_SCALE_UP

    def test_no_forecast_no_change_at_normal_load(self):
        inp = make_inp(current_load=0.50, forecast_load=None)
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.NO_CHANGE

    def test_no_forecast_scale_up_at_high_load(self):
        inp = make_inp(current_load=0.80, forecast_load=None)
        decision = evaluate(inp, make_cfg())
        assert decision.action in (ScalingAction.SCALE_UP, ScalingAction.URGENT_SCALE_UP)


# ── Replica bounds ────────────────────────────────────────────────────────────
class TestReplicaBounds:
    def test_never_exceeds_max_replicas(self):
        inp = make_inp(current_replicas=10, current_load=2.0, forecast_load=2.0)
        decision = evaluate(inp, make_cfg(max_replicas=10))
        assert decision.desired_replicas <= 10

    def test_never_below_min_replicas(self):
        inp = make_inp(current_replicas=1, current_load=0.0, forecast_load=0.0)
        decision = evaluate(inp, make_cfg(min_replicas=1))
        assert decision.desired_replicas >= 1


# ── No change ─────────────────────────────────────────────────────────────────
class TestNoChange:
    def test_no_change_in_normal_operating_band(self):
        inp = make_inp(current_load=0.50, forecast_load=0.50)
        decision = evaluate(inp, make_cfg())
        assert decision.action == ScalingAction.NO_CHANGE
        assert decision.desired_replicas == inp.current_replicas


# ── Decision attributes ───────────────────────────────────────────────────────
class TestDecisionAttributes:
    def test_decision_always_has_reason(self):
        for load in [0.1, 0.5, 0.75, 0.95]:
            inp = make_inp(current_load=load)
            d = evaluate(inp, make_cfg())
            assert d.reason, f"No reason for load={load}"

    def test_decision_carbon_above_flag_correct(self):
        inp_high = make_inp(carbon_gco2_kwh=500.0)
        d_high = evaluate(inp_high, make_cfg())
        assert d_high.carbon_above_threshold is True

        inp_low = make_inp(carbon_gco2_kwh=50.0)
        d_low = evaluate(inp_low, make_cfg())
        assert d_low.carbon_above_threshold is False

    def test_decision_cost_above_flag_correct(self):
        inp_high = make_inp(cost_usd_per_hr=0.20)
        d_high = evaluate(inp_high, make_cfg())
        assert d_high.cost_above_threshold is True

        inp_low = make_inp(cost_usd_per_hr=0.01)
        d_low = evaluate(inp_low, make_cfg())
        assert d_low.cost_above_threshold is False
