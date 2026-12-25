"""HANDLING_MIN_PER_SETUP is a setting; its default must keep today's 8 min/setup.

    cd backend && python3 -m unittest tests.test_handling -v
(needs the app's dependencies, so it is skipped where SQLAlchemy is missing; run it in Docker)
"""
import unittest
from decimal import Decimal

try:
    from app.core.config import settings
    from app.services.pricing import PricingEngine, PricingInputs
    HAVE = True
except ImportError:  # pragma: no cover
    HAVE = False


def inputs():
    return PricingInputs(
        volume_cm3=29.3, surface_area_cm2=151.7, bounding_box_volume_cm3=147.0,
        bbox_x_cm=15.6, bbox_y_cm=2.4, bbox_z_cm=3.9, complexity_score=40.0, removal_ratio=0.2,
        hole_count=2, hole_diameters_mm=[3.77, 6.35], min_wall_thickness_mm=3.0, triangle_count=None,
        material_name="Aluminum 6061-T6", material_category="aluminum", material_density=2.7,
        material_cost_per_kg=Decimal(320), machining_difficulty_factor=0.8,
        material_availability_factor=1.0, scrap_cost_per_kg=Decimal(30), include_scrap_saving=True,
        finish_name="As Machined", finish_cost_multiplier=1.0, finish_fixed_cost=Decimal(0),
        finish_rate_per_kg=Decimal(0), finish_rate_per_sq_inch=Decimal(0),
        finish_rate_per_sq_ft=Decimal(0), finish_rate_per_piece=Decimal(0), finish_lead_time_days=0,
        inspection_name="Standard Visual", inspection_fixed_cost=Decimal(0),
        inspection_percentage_cost=0, inspection_lead_time_days=0,
        machine_name="Standard 3-Axis CNC Mill", hourly_rate=Decimal(800), setup_hour_rate=Decimal(800),
        machine_efficiency=0.75, setup_time_hours=0.5, quantity=1, vendor_margin_pct=18.0,
        platform_commission_pct=8.0, vendor_overhead_pct=15.0, platform_overhead_pct=7.0,
        risk_factor_pct=7.0, vendor_load_pct=70.0, urgent_factor_pct=0.0,
        negotiation_buffer_pct=7.0, min_order_value=Decimal(0), machining_direction_count=3,
    )


@unittest.skipUnless(HAVE, "app dependencies not installed")
class HandlingTests(unittest.TestCase):
    def run_with(self, minutes):
        old = settings.HANDLING_MIN_PER_SETUP
        settings.HANDLING_MIN_PER_SETUP = minutes
        try:
            r = PricingEngine().calculate_price(inputs())
            return r.details["machining"]
        finally:
            settings.HANDLING_MIN_PER_SETUP = old

    def test_default_is_eight_minutes_per_setup(self):
        self.assertEqual(settings.HANDLING_MIN_PER_SETUP, 8.0)

    def test_handling_scales_with_setting(self):
        a, b = self.run_with(8.0), self.run_with(2.0)
        self.assertAlmostEqual(a["handling_time_min"], 4 * b["handling_time_min"], places=3)
        self.assertLess(b["cycle_time_min"], a["cycle_time_min"])

    def test_absurd_values_are_clamped(self):
        self.assertLessEqual(self.run_with(10_000.0)["handling_time_min"], 60.0 * 8)
        self.assertEqual(self.run_with(-5.0)["handling_time_min"], 0.0)


@unittest.skipUnless(HAVE, "app dependencies not installed")
class FixtureTests(unittest.TestCase):
    def price(self, hours=2.0, min_setups=3, qty=1):
        from dataclasses import replace
        old = (settings.FIXTURE_HOURS, settings.FIXTURE_MIN_SETUPS, settings.FIXTURE_MODE)
        settings.FIXTURE_HOURS, settings.FIXTURE_MIN_SETUPS, settings.FIXTURE_MODE = hours, min_setups, "flat"
        try:
            return PricingEngine().calculate_price(replace(inputs(), quantity=qty))
        finally:
            settings.FIXTURE_HOURS, settings.FIXTURE_MIN_SETUPS, settings.FIXTURE_MODE = old

    def test_three_setups_get_one_fixture_at_hours_times_rate(self):
        d = self.price()
        f = d.details["fixture"]
        self.assertEqual(f["fixture_count"], 1)
        self.assertAlmostEqual(f["fixture_total"], 2.0 * 800.0, places=2)
        self.assertTrue(any("setups" in r for r in f["reasons"]))

    def test_fixture_is_one_time_so_per_part_shrinks_with_quantity(self):
        one, ten = self.price(qty=1), self.price(qty=10)
        self.assertAlmostEqual(
            one.details["fixture"]["fixture_cost_per_part"],
            10 * ten.details["fixture"]["fixture_cost_per_part"], places=2)

    def test_zero_hours_turns_it_off_and_lowers_price(self):
        off, on = self.price(hours=0.0), self.price()
        self.assertEqual(off.details["fixture"]["fixture_count"], 0)
        self.assertLess(off.unit_price, on.unit_price)

    def test_too_few_setups_for_threshold_means_no_fixture(self):
        d = self.price(min_setups=9)
        if "warp risk" not in d.details["fixture"]["reasons"]:
            self.assertEqual(d.details["fixture"]["fixture_count"], 0)


if __name__ == "__main__":
    unittest.main()
