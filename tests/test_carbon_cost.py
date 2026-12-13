"""
tests/test_carbon_cost.py
==========================
Unit tests for the carbon and cost signal providers.

Tests cover:
- Fixture always returns data (no API key needed)
- Fixture values within realistic range (100–600 gCO2/kWh)
- Fixture 24-hour profile has 24 entries
- Cost provider returns positive values
- Cost 24h profile has 24 entries
- CostReading has correct source label ("simulated_curve")
- Carbon fixture source label is "fixture"
"""

import os
import sys
from datetime import UTC, datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'carbon-cost-service'))

from carbon_provider import FIXTURE_HOURLY_CARBON, get_carbon_intensity, get_fixture_profile
from cost_provider import get_cost, get_cost_profile_24h


# ── Carbon provider ───────────────────────────────────────────────────────────
class TestCarbonProvider:
    def test_fixture_returns_reading_without_api_key(self):
        """Should always work without any API key."""
        # Ensure API key is not set for this test
        original = os.environ.pop("ELECTRICITY_MAPS_API_KEY", None)
        try:
            import carbon_provider
            carbon_provider.ELECTRICITY_MAPS_API_KEY = ""
            reading = get_carbon_intensity(zone="IN-NO")
            assert reading is not None
            assert reading.value_gco2_kwh > 0
        finally:
            if original:
                os.environ["ELECTRICITY_MAPS_API_KEY"] = original
                import carbon_provider
                carbon_provider.ELECTRICITY_MAPS_API_KEY = original

    def test_fixture_value_realistic_range(self):
        reading = get_carbon_intensity(zone="IN-NO")
        # Fixture values must be in the range we defined (see FIXTURE_HOURLY_CARBON)
        assert 100 <= reading.value_gco2_kwh <= 800, (
            f"Carbon value {reading.value_gco2_kwh} outside realistic fixture range"
        )

    def test_fixture_source_label(self):
        """Fixture should label itself as fixture or fixture_fallback, not live."""
        import carbon_provider
        carbon_provider.ELECTRICITY_MAPS_API_KEY = ""
        reading = get_carbon_intensity()
        assert "fixture" in reading.source

    def test_fixture_profile_has_24_hours(self):
        profile = get_fixture_profile()
        assert len(profile) == 24

    def test_fixture_profile_structure(self):
        profile = get_fixture_profile()
        for entry in profile:
            assert "hour_utc" in entry
            assert "carbon_gco2_kwh" in entry
            assert "source" in entry
            assert 0 <= entry["hour_utc"] <= 23
            assert entry["carbon_gco2_kwh"] > 0

    def test_fixture_profile_24_values_constant(self):
        """The fixture array should have exactly 24 values."""
        assert len(FIXTURE_HOURLY_CARBON) == 24

    def test_all_fixture_values_positive(self):
        for v in FIXTURE_HOURLY_CARBON:
            assert v > 0, f"Found non-positive carbon fixture value: {v}"

    def test_reading_has_timestamp(self):
        import time
        before = time.time()
        reading = get_carbon_intensity()
        after = time.time()
        assert before <= reading.timestamp <= after


# ── Cost provider ─────────────────────────────────────────────────────────────
class TestCostProvider:
    def test_cost_returns_positive_value(self):
        reading = get_cost()
        assert reading.value_usd_per_replica_hour > 0

    def test_cost_source_is_simulated(self):
        reading = get_cost()
        assert reading.source == "simulated_curve"

    def test_cost_note_contains_simulated_label(self):
        reading = get_cost()
        assert "SIMULATED" in reading.note or "simulated" in reading.note.lower()

    def test_cost_value_reasonable_range(self):
        """Cost should be between $0.01 and $0.20 per replica-hour (simulated)."""
        reading = get_cost()
        assert 0.01 <= reading.value_usd_per_replica_hour <= 0.20, (
            f"Simulated cost {reading.value_usd_per_replica_hour} outside expected range"
        )

    def test_cost_varies_by_hour(self):
        """Cost should differ between peak and off-peak hours (non-constant)."""
        midnight = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
        midday = datetime(2024, 1, 1, 14, 0, tzinfo=UTC)
        cost_midnight = get_cost(at=midnight).value_usd_per_replica_hour
        cost_midday = get_cost(at=midday).value_usd_per_replica_hour
        # They should differ (not a flat constant)
        assert cost_midnight != cost_midday

    def test_cost_profile_24h_has_24_entries(self):
        profile = get_cost_profile_24h()
        assert len(profile) == 24

    def test_cost_profile_structure(self):
        profile = get_cost_profile_24h()
        for entry in profile:
            assert "hour_utc" in entry
            assert "cost_usd_per_replica_hour_simulated" in entry
            assert "source" in entry
            assert entry["source"] == "SIMULATED"
            assert entry["cost_usd_per_replica_hour_simulated"] > 0

    def test_cost_hour_utc_matches_input(self):
        for hour in [0, 6, 12, 18, 23]:
            dt = datetime(2024, 1, 1, hour, 0, tzinfo=UTC)
            reading = get_cost(at=dt)
            assert reading.hour_utc == hour
