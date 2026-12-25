"""Tests for the feature-based cutting model (app/services/cutting.py).

Standard library only, so they run anywhere:
    cd backend && python3 -m unittest tests.test_cutting -v

Two kinds of test. Formula tests pin the model to published worked examples
(CNC Cookbook, cutting-speed-formulas-lesson-6). Property tests check that the
estimate behaves like machining: more depth costs more, a tighter tolerance never
makes a part faster, a weaker spindle never removes material faster.
"""
import math
import os
import unittest

from app.services import cutting as c

INCH = 25.4


class FormulaTests(unittest.TestCase):
    def test_cnc_cookbook_spindle_speed_example(self):
        # Their example: 800 SFM on a 0.5 in cutter -> 6112 RPM.
        vc = 800 * 0.3048  # SFM -> m/min
        self.assertAlmostEqual(c.rpm_for_surface_speed(vc, 0.5 * INCH, 1e9), 6112, delta=2)

    def test_cnc_cookbook_feed_example(self):
        # 6112 RPM, 0.001 in chip load, 4 flutes -> 24.448 IPM.
        feed = c.table_feed_mm_min(6112, 0.001 * INCH, 4)
        self.assertAlmostEqual(feed / INCH, 24.448, places=3)

    def test_mrr_is_width_times_depth_times_feed(self):
        self.assertAlmostEqual(c.mrr_cm3_min(3.0, 6.0, 1000.0), 18.0)

    def test_power_limited_mrr(self):
        # 5.25 kW reaching the cut, kc 2000 N/mm2 -> 157.5 cm3/min.
        self.assertAlmostEqual(c.power_limited_mrr_cm3_min(2000.0, 7.5, 0.7), 157.5)

    def test_rpm_is_capped_by_the_machine(self):
        self.assertEqual(c.rpm_for_surface_speed(300.0, 2.0, 8000.0), 8000.0)

    def test_rejects_non_positive_diameter(self):
        with self.assertRaises(ValueError):
            c.rpm_for_surface_speed(100.0, 0.0, 8000.0)


class RoughingTests(unittest.TestCase):
    def test_cutter_is_half_the_smallest_dimension_snapped_to_standard(self):
        self.assertEqual(c.roughing_cutter_mm((6.0, 4.0, 1.2)), 6.0)  # 12 mm min -> 6
        self.assertEqual(c.roughing_cutter_mm((20.0, 15.0, 5.0)), 25.0)  # 50 mm min -> 25
        self.assertEqual(c.roughing_cutter_mm((20.0, 15.0, 3.0)), 12.0)  # 30 mm min -> 12 (<=15)

    def test_weaker_spindle_never_removes_faster(self):
        cut = c.CUTTING_DATA["steel"]
        strong = c.roughing_rate(cut, c.MachineSpec(spindle_kw=15.0), 20.0)["effective_cm3_min"]
        weak = c.roughing_rate(cut, c.MachineSpec(spindle_kw=1.0), 20.0)["effective_cm3_min"]
        self.assertLessEqual(weak, strong)
        self.assertEqual(c.roughing_rate(cut, c.MachineSpec(spindle_kw=1.0), 20.0)["limited_by"], "spindle power")

    def test_harder_materials_are_slower(self):
        m = c.MachineSpec()
        rate = lambda k: c.roughing_rate(c.CUTTING_DATA[k], m, 12.0)["effective_cm3_min"]
        self.assertGreater(rate("aluminum"), rate("steel"))
        self.assertGreater(rate("steel"), rate("stainless"))
        self.assertGreater(rate("stainless"), rate("titanium"))


class HoleTests(unittest.TestCase):
    def setUp(self):
        self.cut = c.CUTTING_DATA["aluminum"]
        self.m = c.MachineSpec()
        self.rate = 10.0  # cm3/min, for interpolation of large holes
        self.fin = 10.0   # cm2/min

    def hole(self, d, depth, tier="general"):
        return c.hole_operations(self.cut, self.m, c.Hole(d, depth), tier, self.rate, self.fin)

    def test_deeper_hole_takes_longer(self):
        self.assertGreater(self.hole(6.0, 30.0)["seconds"], self.hole(6.0, 10.0)["seconds"])

    def test_pecking_only_beyond_three_diameters(self):
        shallow = [o["op"] for o in self.hole(6.0, 15.0)["operations"]]
        deep = [o["op"] for o in self.hole(6.0, 30.0)["operations"]]
        self.assertFalse(any(o.startswith("peck") for o in shallow))
        self.assertTrue(any(o.startswith("peck") for o in deep))

    def test_tap_drill_diameter_is_tapped(self):
        ops = [o["op"] for o in self.hole(5.0, 12.0)["operations"]]  # M6 tap drill
        self.assertIn("tap M6", ops)
        self.assertNotIn("tap M6", [o["op"] for o in self.hole(5.6, 12.0)["operations"]])

    def test_tighter_tolerance_never_faster(self):
        g = self.hole(8.0, 16.0, "general")["seconds"]
        p = self.hole(8.0, 16.0, "precision")["seconds"]
        t = self.hole(8.0, 16.0, "tight")["seconds"]
        self.assertLessEqual(g, p)  # +/-0.05 on a drilled Ø8 is still inside what a drill holds (IT11)
        self.assertLess(p, t)       # +/-0.01 needs a reamer

    def test_unknown_depth_is_flagged_and_assumed(self):
        r = c.hole_operations(self.cut, self.m, c.Hole(6.0, None), "general", self.rate, self.fin)
        self.assertTrue(r["depth_assumed"])
        self.assertEqual(r["depth_mm"], 12.0)

    def test_large_hole_is_interpolated_not_drilled_solid(self):
        ops = [o["op"] for o in self.hole(40.0, 20.0)["operations"]]
        self.assertIn("pilot drill", ops)
        self.assertIn("interpolate bore", ops)


class EstimateTests(unittest.TestCase):
    L_BRACKET = c.PartFeatures(volume_cm3=16.8, surface_area_cm2=52.0, bbox_cm=(6.0, 4.0, 1.2))

    def test_breakdown_adds_up(self):
        r = c.estimate_cycle(self.L_BRACKET, "aluminum")
        self.assertAlmostEqual(sum(l["minutes"] for l in r["lines"]), r["total_min"], places=3)
        self.assertGreater(r["total_min"], 0)

    def test_no_holes_means_no_hole_time(self):
        r = c.estimate_cycle(self.L_BRACKET, "aluminum")
        self.assertEqual(next(l for l in r["lines"] if l["name"] == "Holes")["minutes"], 0)

    def test_holes_add_time_and_tools(self):
        base = c.estimate_cycle(self.L_BRACKET, "aluminum")
        holed = c.estimate_cycle(
            c.PartFeatures(16.8, 52.0, (6.0, 4.0, 1.2), holes=(c.Hole(5.0, 12.0), c.Hole(9.0, 12.0))), "aluminum"
        )
        self.assertGreater(holed["total_min"], base["total_min"])
        self.assertGreater(len(holed["tools"]), len(base["tools"]))

    def test_tolerance_slows_finishing_but_not_roughing(self):
        g = c.estimate_cycle(self.L_BRACKET, "aluminum", tolerance_tier="general")
        t = c.estimate_cycle(self.L_BRACKET, "aluminum", tolerance_tier="tight")
        line = lambda r, n: next(l for l in r["lines"] if l["name"] == n)["minutes"]
        self.assertEqual(line(g, "Roughing"), line(t, "Roughing"))
        self.assertAlmostEqual(line(t, "Finishing"), 2.0 * line(g, "Finishing"), places=3)

    def test_hole_volume_is_not_double_counted_in_roughing(self):
        no_hole = c.estimate_cycle(c.PartFeatures(16.8, 52.0, (6.0, 4.0, 1.2)), "aluminum")
        # Same solid volume: a part with a hole has a bigger box-minus-part only because
        # the hole is void. Roughing must use box - part - hole, i.e. not grow with the hole.
        with_hole = c.estimate_cycle(
            c.PartFeatures(16.8, 52.0, (6.0, 4.0, 1.2), holes=(c.Hole(9.0, 12.0),)), "aluminum"
        )
        r = lambda x: next(l for l in x["lines"] if l["name"] == "Roughing")["minutes"]
        self.assertLessEqual(r(with_hole), r(no_hole))

    def test_unknown_material_falls_back_and_says_so(self):
        r = c.estimate_cycle(self.L_BRACKET, "unobtainium")
        self.assertTrue(any("steel cutting data" in a for a in r["assumptions"]))

    def test_degenerate_inputs_do_not_crash_or_go_negative(self):
        r = c.estimate_cycle(c.PartFeatures(0.0, 0.0, (0.0, 0.0, 0.0)), "aluminum")
        self.assertGreaterEqual(r["total_min"], 0.0)
        self.assertTrue(math.isfinite(r["total_min"]))

    def test_harder_material_is_slower_for_the_same_part(self):
        al = c.estimate_cycle(self.L_BRACKET, "aluminum")["total_min"]
        ti = c.estimate_cycle(self.L_BRACKET, "titanium")["total_min"]
        self.assertGreater(ti, al)


class ChipThicknessForceTests(unittest.TestCase):
    def _cut(self, **kw):
        base = dict(key="x", vc_rough=150, vc_finish=180, fz_rough_per_mm=0.0067,
                    vc_drill=100, fn_drill_per_mm=0.015, kc=1700, flutes=4)
        base.update(kw)
        return c.CuttingData(**base)

    def test_thin_chips_raise_the_working_force_above_kc1(self):
        cut = self._cut(kc1=1700, mc=0.25)
        kc, basis = c.operating_kc(cut, 0.05)
        self.assertAlmostEqual(kc, 1700 * 0.05 ** -0.25, places=6)
        self.assertGreater(kc, 1700)
        self.assertIn("kc1", basis)

    def test_force_equals_kc1_at_one_mm_chip(self):
        kc, _ = c.operating_kc(self._cut(kc1=1700, mc=0.25), 1.0)
        self.assertAlmostEqual(kc, 1700.0)

    def test_missing_mc_falls_back_to_fixed_kc(self):
        kc, basis = c.operating_kc(self._cut(kc=700), 0.05)
        self.assertEqual(kc, 700.0)
        self.assertIn("fixed kc", basis)

    def test_mean_chip_thickness_formula(self):
        self.assertAlmostEqual(c.mean_chip_thickness_mm(0.1, 0.25), 0.05)

    def test_power_limited_rate_falls_when_force_model_is_on(self):
        machine = c.MachineSpec(spindle_kw=1.0)  # low power so power is the limit
        plain = c.roughing_rate(self._cut(), machine, 10.0)
        with_mc = c.roughing_rate(self._cut(kc1=1700, mc=0.25), machine, 10.0)
        self.assertLess(with_mc["power_limited_cm3_min"], plain["power_limited_cm3_min"])
        self.assertGreater(with_mc["kc_n_mm2"], 1700)

    def test_config_requires_kc1_and_mc_together(self):
        entry = dict(vc_rough=150, vc_finish=180, fz_rough_per_mm=0.0067, vc_drill=100,
                     fn_drill_per_mm=0.015, kc=1700, flutes=4)
        for extra in ({"kc1": 1700}, {"mc": 0.25}, {"kc1": 1700, "mc": 1.5}, {"kc1": -1, "mc": 0.25}):
            with self.assertRaises(c.ConfigError):
                c.parse_config({"cutting_data": {"steel": {**entry, **extra}}})
        ok = c.parse_config({"cutting_data": {"steel": {**entry, "kc1": 1700, "mc": 0.25}}})
        self.assertEqual(ok.cutting_data["steel"].mc, 0.25)


class ManufacturerResearchFileTests(unittest.TestCase):
    """The cited data file ships with the repo; it must always parse and stay honest."""

    PATH = os.path.join(os.path.dirname(__file__), "..", "data", "cutting_model.manufacturer_research.json")

    def test_file_parses_and_is_not_claimed_verified(self):
        cfg = c.get_config(self.PATH)
        for key in ("aluminum", "steel", "stainless", "titanium"):
            self.assertEqual(cfg.cutting_data[key].status, "unverified")
            self.assertTrue(cfg.cutting_data[key].source)

    def test_wrought_aluminium_has_no_invented_mc(self):
        al = c.get_config(self.PATH).cutting_data["aluminum"]
        self.assertIsNone(al.mc)
        self.assertIsNone(al.kc1)

    def test_other_materials_keep_built_in_data(self):
        cfg = c.get_config(self.PATH)
        self.assertEqual(cfg.cutting_data["brass"], c.CUTTING_DATA["brass"])

    def test_estimates_are_finite_for_every_material(self):
        cfg = c.get_config(self.PATH)
        part = c.PartFeatures(40.0, 120.0, (6.0, 5.0, 4.0), (c.Hole(6.0, 12.0),), 30)
        for key in cfg.cutting_data:
            r = c.estimate_cycle(part, key, cfg.machine, data=cfg.cutting_data)
            self.assertTrue(math.isfinite(r["total_min"]) and r["total_min"] > 0, key)


class FlatVsCurvedFinishingTests(unittest.TestCase):
    def _est(self, planar, area=200.0, tier="general", machine=None):
        part = c.PartFeatures(60.0, area, (8.0, 6.0, 4.0), (), None, planar)
        return c.estimate_cycle(part, "aluminum", machine, tier)

    def _finish(self, r):
        return next(l for l in r["lines"] if l["name"] == "Finishing")["minutes"]

    def test_flat_area_finishes_faster_than_curved(self):
        self.assertLess(self._finish(self._est(200.0)), self._finish(self._est(0.0)))

    def test_unknown_planar_area_equals_all_curved_and_says_so(self):
        unknown = self._est(None)
        self.assertAlmostEqual(self._finish(unknown), self._finish(self._est(0.0)), places=9)
        self.assertTrue(any("Flat vs curved" in a for a in unknown["assumptions"]))

    def test_more_flat_area_never_costs_more(self):
        times = [self._finish(self._est(p)) for p in (0.0, 50.0, 100.0, 150.0, 200.0)]
        self.assertEqual(times, sorted(times, reverse=True))

    def test_flat_area_beyond_total_is_clamped(self):
        self.assertAlmostEqual(self._finish(self._est(9999.0)), self._finish(self._est(200.0)), places=9)

    def test_rate_ratio_follows_stepover_ratio(self):
        cut = c.CUTTING_DATA["aluminum"]
        m = c.MachineSpec()
        flat = c.finishing_rate_cm2_min(cut, m, stepover_ratio=m.flat_stepover_ratio)
        curved = c.finishing_rate_cm2_min(cut, m)
        self.assertAlmostEqual(flat / curved, m.flat_stepover_ratio / m.curved_stepover_ratio, places=9)

    def test_tolerance_still_scales_both(self):
        g, t = self._finish(self._est(100.0)), self._finish(self._est(100.0, tier="tight"))
        self.assertAlmostEqual(t / g, 2.0, places=3)  # minutes are reported to 4 dp

    def test_stepover_ratios_are_validated(self):
        for bad in (0.0, 1.5, "x"):
            with self.assertRaises(c.ConfigError):
                c.parse_config({"machine": {"flat_stepover_ratio": bad}})
        ok = c.parse_config({"machine": {"flat_stepover_ratio": 0.5, "curved_stepover_ratio": 0.2}})
        self.assertEqual(ok.machine.flat_stepover_ratio, 0.5)


if __name__ == "__main__":
    unittest.main()


class DrillingDataTests(unittest.TestCase):
    def test_steel_and_titanium_drilling_follow_seco_derating(self):
        s, t = c.CUTTING_DATA["steel"], c.CUTTING_DATA["titanium"]
        self.assertEqual((s.vc_drill, s.fn_drill_per_mm), (114.0, 0.019))
        self.assertEqual((t.vc_drill, t.fn_drill_per_mm), (33.0, 0.010))
        self.assertIn("Seco", s.source)
        self.assertEqual(s.status, "unverified")
