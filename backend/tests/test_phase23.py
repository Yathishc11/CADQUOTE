"""Tests for per-feature requirements, pockets, tool-list costing, scrap and confidence.

    cd backend && python3 -m unittest tests.test_phase23 -v
"""
import csv
import math
import os
import tempfile
import unittest

from app.services import calibration as cal
from app.services import cutting as c
from app.services import scrap as sc
from app.services import tooling as tl
from app.services.requirements import apply_requirements

PART = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (c.Hole(6.8, 15.0), c.Hole(8.0, 20.0)), 60, 200.0)


def total(features, tier="general", **kw):
    return c.estimate_cycle(features, "aluminum", tolerance_tier=tier, **kw)


class PocketTests(unittest.TestCase):
    def test_small_corner_radius_forces_a_small_cutter(self):
        pk = c.Pocket(10.0, 15.0, min_corner_radius_mm=2.0)
        self.assertEqual(c.pocket_cutter_mm(pk, 16.0), 4.0)

    def test_unknown_radius_uses_general_cutter_and_says_so(self):
        r = total(c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), None, 200.0, (c.Pocket(10.0, 15.0),)))
        self.assertTrue(any("no corner radius" in a for a in r["assumptions"]))

    def test_tighter_corner_radius_never_makes_the_part_faster(self):
        def t(radius):
            pk = c.Pocket(12.0, 15.0, min_corner_radius_mm=radius)
            return total(c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), None, 200.0, (pk,)))["total_min"]
        self.assertGreaterEqual(t(2.0), t(5.0))
        self.assertGreaterEqual(t(5.0), t(10.0))

    def test_pocket_adds_its_own_cutter_to_the_tool_list(self):
        pk = c.Pocket(12.0, 15.0, min_corner_radius_mm=2.0)
        r = total(c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), None, 200.0, (pk,)))
        self.assertTrue(any(u["kind"] == "end mill" and u["diameter_mm"] == 4.0 for u in r["tool_uses"]))

    def test_pocket_volume_is_not_removed_twice(self):
        base = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), None, 200.0)
        with_pocket = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), None, 200.0,
                                     (c.Pocket(12.0, 15.0, min_corner_radius_mm=50.0),))
        # a pocket whose cutter equals the general one must not cost more roughing than none at all
        self.assertAlmostEqual(total(base)["lines"][0]["minutes"], total(with_pocket)["lines"][0]["minutes"], delta=0.02)


class RequirementTests(unittest.TestCase):
    def test_unconfirmed_requirement_changes_nothing(self):
        rep = apply_requirements(PART, [{"type": "hole", "diameter_mm": 8.0, "tolerance_tier": "tight", "confirmed": False}])
        self.assertEqual(rep.features, PART)
        self.assertEqual(len(rep.ignored), 1)
        self.assertIn("not confirmed", rep.ignored[0]["reason"])

    def test_confirmed_hole_tolerance_is_per_hole(self):
        rep = apply_requirements(PART, [{"type": "hole", "diameter_mm": 8.0, "tolerance_tier": "tight", "confirmed": True}])
        self.assertEqual([h.tolerance_tier for h in rep.features.holes], [None, "tight"])
        self.assertGreater(total(rep.features)["total_min"], total(PART)["total_min"])

    def test_tight_hole_does_not_slow_the_whole_part_finish(self):
        rep = apply_requirements(PART, [{"type": "hole", "diameter_mm": 8.0, "tolerance_tier": "tight", "confirmed": True}])
        fin = lambda r: next(l for l in r["lines"] if l["name"] == "Finishing")["minutes"]
        self.assertAlmostEqual(fin(total(rep.features)), fin(total(PART)), places=6)

    def test_unknown_hole_and_bad_values_are_ignored_with_a_reason(self):
        rep = apply_requirements(PART, [
            {"type": "hole", "diameter_mm": 99.0, "tolerance_tier": "tight", "confirmed": True},
            {"type": "thread", "diameter_mm": 6.8, "thread": "M99", "confirmed": True},
            {"type": "surface_roughness", "ra_um": -1, "confirmed": True},
            {"type": "mystery", "confirmed": True},
            {"type": "hole", "diameter_mm": 8.0, "tolerance_tier": "tight", "confirmed": True, "source": "psychic"},
        ])
        self.assertEqual(len(rep.accepted), 0)
        self.assertEqual(len(rep.ignored), 5)
        self.assertEqual(rep.features, PART)

    def test_explicit_thread_is_tapped_even_when_size_is_not_a_tap_drill(self):
        rep = apply_requirements(PART, [{"type": "thread", "diameter_mm": 8.0, "thread": "M10", "confirmed": True}])
        ops = [o["op"] for h in total(rep.features)["holes"] for o in h["operations"]]
        self.assertIn("tap M10", ops)

    def test_finer_roughness_never_makes_finishing_faster(self):
        def fin(ra):
            f = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), None, 100.0, (), ra)
            return next(l for l in total(f)["lines"] if l["name"] == "Finishing")["minutes"]
        self.assertGreaterEqual(fin(0.8), fin(1.6))
        self.assertGreaterEqual(fin(1.6), fin(3.2))
        self.assertGreaterEqual(fin(3.2), fin(None))


class ToolingTests(unittest.TestCase):
    ROW = dict(tool_id="T1", supplier="TestCo", series="s", kind="drill", diameter_mm="6.8", thread="",
               flutes="2", coating="", iso_groups="N;P", price_inr="1000", life_min="100",
               source="test fixture", status="unverified")

    def tool(self, **kw):
        return tl.parse_catalog([{**self.ROW, **kw}])[0]

    def test_cost_is_minutes_over_life_times_price(self):
        t = self.tool()
        r = tl.cost_tool_list([{"kind": "drill", "diameter_mm": 6.8, "thread": "", "minutes": 5.0}], [t], "aluminum", 80.0)
        self.assertAlmostEqual(r["per_part_inr"], 5.0 / 100.0 * 1000.0)
        self.assertEqual(r["coverage_pct"], 100.0)

    def test_missing_tool_is_charged_at_fallback_rate_and_listed(self):
        r = tl.cost_tool_list([{"kind": "drill", "diameter_mm": 9.0, "thread": "", "minutes": 30.0}], [self.tool()], "aluminum", 80.0)
        self.assertAlmostEqual(r["per_part_inr"], 40.0)
        self.assertEqual(len(r["unpriced"]), 1)
        self.assertEqual(r["coverage_pct"], 0.0)

    def test_tool_must_suit_the_material_group(self):
        self.assertIsNone(tl.select_tool([self.tool()], "drill", 6.8, "titanium"))
        self.assertIsNotNone(tl.select_tool([self.tool()], "drill", 6.8, "steel"))

    def test_cheapest_per_minute_wins(self):
        cheap = self.tool(tool_id="cheap", price_inr="500", life_min="100")
        dear = self.tool(tool_id="dear", price_inr="900", life_min="100")
        self.assertEqual(tl.select_tool([dear, cheap], "drill", 6.8, "aluminum").tool_id, "cheap")

    def test_taps_match_by_thread(self):
        tap = self.tool(kind="tap", thread="M8", diameter_mm="8")
        self.assertIsNotNone(tl.select_tool([tap], "tap", 8.0, "aluminum", "M8"))
        self.assertIsNone(tl.select_tool([tap], "tap", 8.0, "aluminum", "M6"))

    def test_bad_rows_are_rejected(self):
        for bad in ({"kind": "laser"}, {"price_inr": "0"}, {"life_min": "-1"}, {"iso_groups": "Q"}, {"source": ""}):
            with self.assertRaises(tl.CatalogError):
                self.tool(**bad)

    def test_insert_cost_is_per_edge(self):
        # box of 10 at 6001 -> 600.1 per insert; 3 edges -> 200.03 per edge; 15 min per edge
        ins = self.tool(kind="insert", pack_qty="10", edges_per_insert="3", price_inr="6001", life_min="15")
        self.assertAlmostEqual(ins.price_per_life_inr, 6001 / 30)
        r = tl.cost_tool_list([{"kind": "insert", "diameter_mm": 6.8, "thread": "", "minutes": 7.5}], [ins], "aluminum", 80.0)
        self.assertAlmostEqual(r["per_part_inr"], 7.5 / 15 * 6001 / 30, places=3)

    def test_insert_needs_pack_and_edges(self):
        for bad in ({"pack_qty": "", "edges_per_insert": "3"}, {"pack_qty": "10", "edges_per_insert": ""},
                    {"pack_qty": "0", "edges_per_insert": "3"}, {"pack_qty": "2.5", "edges_per_insert": "3"}):
            with self.assertRaises(tl.CatalogError):
                self.tool(kind="insert", **bad)

    def test_regrinds_spread_the_cost_over_every_life(self):
        # tool 10,000; two regrinds at 2,000 each -> (10,000 + 4,000) / 3 per life
        t = self.tool(price_inr="10000", regrinds="2", regrind_cost_inr="2000")
        self.assertAlmostEqual(t.price_per_life_inr, 14000 / 3)
        self.assertAlmostEqual(self.tool(price_inr="10000", pack_qty="5").price_per_life_inr, 2000.0)

    def test_regrind_rows_are_validated(self):
        for bad in ({"regrinds": "2"}, {"regrinds": "-1", "regrind_cost_inr": "5"}, {"regrinds": "x"}):
            with self.assertRaises(tl.CatalogError):
                self.tool(**bad)
        with self.assertRaises(tl.CatalogError):
            self.tool(kind="insert", pack_qty="10", edges_per_insert="3", regrinds="1", regrind_cost_inr="5")

    def test_insert_cutter_competes_with_solid_end_mill(self):
        solid = self.tool(tool_id="solid", kind="end mill", diameter_mm="20", price_inr="9000", life_min="60")
        ins = self.tool(tool_id="ins", kind="insert", diameter_mm="20", pack_qty="10", edges_per_insert="2",
                        price_inr="6000", life_min="20")
        # solid: 150 INR/min; insert: 6000/20 per edge = 300 per 20 min = 15 INR/min
        self.assertEqual(tl.select_tool([solid, ins], "end mill", 20.0, "aluminum").tool_id, "ins")
        r = tl.cost_tool_list([{"kind": "end mill", "diameter_mm": 20.0, "thread": "", "minutes": 10.0}],
                              [solid, ins], "aluminum", 80.0)
        self.assertEqual(r["lines"][0]["kind"], "insert")
        self.assertAlmostEqual(r["per_part_inr"], 150.0)

    def test_old_catalogue_rows_are_unchanged(self):
        t = self.tool()
        self.assertEqual((t.pack_qty, t.edges_per_insert), (1, 1))
        self.assertAlmostEqual(t.price_per_life_inr, 1000.0)

    def test_catalogue_file_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "cat.csv")
            with open(path, "w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=tl.CATALOG_COLUMNS)
                w.writeheader()
                w.writerow(self.ROW)
            self.assertEqual(len(tl.get_catalog(path)), 1)
            with open(path, "w") as fh:
                fh.write("tool_id\nx\n")
            os.utime(path, (1, 1))
            with self.assertRaises(tl.CatalogError):
                tl.get_catalog(path)

    def test_feature_model_tool_minutes_add_up_to_cutting_time(self):
        r = total(PART)
        cutting = sum(l["minutes"] for l in r["lines"] if l["name"] != "Tool changes")
        # position moves are not tied to a tool, so tool minutes are at most the cutting time
        self.assertLessEqual(sum(u["minutes"] for u in r["tool_uses"]), cutting + 1e-6)
        self.assertGreater(sum(u["minutes"] for u in r["tool_uses"]), 0.8 * cutting)


class ScrapTests(unittest.TestCase):
    def test_risk_drivers_raise_probability(self):
        base = sc.scrap_probability("aluminum", "general")["probability"]
        self.assertGreater(sc.scrap_probability("aluminum", "tight")["probability"], base)
        self.assertGreater(sc.scrap_probability("titanium", "general")["probability"], base)
        self.assertGreater(sc.scrap_probability("aluminum", "general", min_wall_mm=1.0)["probability"], base)
        self.assertGreater(sc.scrap_probability("aluminum", "general", deepest_hole_ratio=12)["probability"], base)
        self.assertGreater(sc.scrap_probability("aluminum", "general", number_of_setups=4)["probability"], base)

    def test_warp_prone_parts_are_not_charged_thin_wall_twice(self):
        a = sc.scrap_probability("aluminum", "general", min_wall_mm=1.0, warp_prone=True)["probability"]
        self.assertEqual(a, sc.scrap_probability("aluminum", "general")["probability"])

    def test_probability_is_capped(self):
        p = sc.scrap_probability("titanium", "tight", 8, 1.0, 20, 50)
        self.assertLessEqual(p["probability"], sc.SCRAP_COEFFICIENTS["max"])

    def test_yield_arithmetic(self):
        a = sc.scrap_allowance(100, 0.05, 200.0)
        self.assertAlmostEqual(a["expected_scrap_pieces"], 100 * 0.05 / 0.95, places=3)
        self.assertAlmostEqual(a["cost_per_good_part"], 200.0 * (100 * 0.05 / 0.95) / 100, places=3)

    def test_uplift_percentage_does_not_depend_on_lot_size(self):
        self.assertAlmostEqual(sc.scrap_allowance(1, 0.04, 100.0)["uplift_pct"],
                               sc.scrap_allowance(500, 0.04, 100.0)["uplift_pct"], places=2)

    def test_zero_probability_costs_nothing(self):
        self.assertEqual(sc.scrap_allowance(10, 0.0, 100.0)["cost_per_good_part"], 0.0)

    def test_history_dominates_as_it_grows(self):
        prior = 0.02
        few = sc.blend_with_history(prior, 10, 5)["probability"]
        many = sc.blend_with_history(prior, 1000, 50)["probability"]
        self.assertLess(abs(many - 0.05), abs(few - 0.05))
        with self.assertRaises(ValueError):
            sc.blend_with_history(prior, 5, 6)

    def test_summarise_history(self):
        s = sc.summarise_history([{"material": "steel", "tolerance_tier": "tight", "pieces_made": 10, "pieces_scrapped": 1},
                                  {"material": "steel", "tolerance_tier": "tight", "pieces_made": 20, "pieces_scrapped": 0}])
        self.assertEqual(s["steel/tight"], {"made": 30, "scrapped": 1})


class ConfidenceTests(unittest.TestCase):
    def test_uncalibrated_gives_no_range(self):
        r = total(PART)["confidence"]
        self.assertFalse(r["calibrated"])
        self.assertNotIn("low_min", r)

    def test_calibrated_range_brackets_the_estimate(self):
        r = total(PART, confidence={"band_pct": 30.0, "n_samples": 12})["confidence"]
        t = total(PART)["total_min"]
        self.assertTrue(r["calibrated"])
        self.assertLess(r["low_min"], t)
        self.assertGreater(r["high_min"], t)
        self.assertAlmostEqual(r["high_min"] / t, 1.3, places=3)

    def test_config_validates_confidence_block(self):
        for bad in ({"band_pct": 0}, {"band_pct": "x"}, {"band_pct": 20, "n_samples": 0}):
            with self.assertRaises(c.ConfigError):
                c.parse_config({"confidence": bad})
        self.assertEqual(c.parse_config({"confidence": {"band_pct": 25, "n_samples": 8}}).confidence["band_pct"], 25)

    def test_leave_one_out_error_is_measured_out_of_sample(self):
        truth = c.MachineSpec(toolpath_efficiency=0.3, finish_efficiency=0.55, face_overhead_min=0.04, spindle_kw=1.0)
        base = c.ModelConfig(cutting_data=c.CUTTING_DATA, machine=c.MachineSpec(spindle_kw=1.0))
        samples = []
        for i in range(10):
            f = c.PartFeatures(30.0 + 12 * i, 150.0 + 45 * i, (8.0 + i, 6.0 + i / 2, 3.0 + i / 3),
                               (c.Hole(6.8, 12.0),) * (i % 4), 40 + 17 * i, None)
            t = c.estimate_cycle(f, "aluminum", truth)["total_min"] * (1.0 + (0.04 if i % 2 else -0.04))
            samples.append(cal.Sample(f"p{i}", "aluminum", f, "general", t))
        res = cal.fit(samples, base)
        self.assertIsNotNone(res.loo)
        self.assertEqual(res.loo["n"], 10)
        self.assertLess(res.loo["p80_abs_error_pct"], 30.0)
        out = cal.to_config_json(res, 10, base)
        self.assertIn("confidence", out)
        self.assertEqual(out["confidence"]["n_samples"], 10)
        c.parse_config(out)  # the written file must load

    def test_too_few_parts_write_no_confidence(self):
        base = c.ModelConfig(cutting_data=c.CUTTING_DATA, machine=c.MachineSpec(spindle_kw=1.0))
        samples = [cal.Sample(f"p{i}", "aluminum",
                              c.PartFeatures(30.0 + 12 * i, 150.0 + 45 * i, (8.0 + i, 6.0, 3.0), (), 40 + 17 * i),
                              "general", 5.0 + i) for i in range(cal.MIN_SAMPLES)]
        res = cal.fit(samples, base)
        self.assertIsNone(res.loo)
        self.assertNotIn("confidence", cal.to_config_json(res, len(samples), base))


class ToleranceByFeatureTests(unittest.TestCase):
    def ops(self, d, **kw):
        part = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (c.Hole(d, 16.0, **kw),), 40, 200.0)
        r = total(part, tier=kw.pop("part_tier", "general"))
        return [o["op"] for o in r["holes"][0]["operations"]], r["holes"][0]

    def test_iso_it_widths(self):
        self.assertEqual(c.iso_it_um(8.0, 7), 15.0)    # IT7, 6-10 mm
        self.assertEqual(c.iso_it_um(12.0, 11), 110.0) # IT11, 10-18 mm
        self.assertEqual(c.iso_it_um(25.0, 6), 13.0)   # IT6, 18-30 mm

    def test_process_follows_the_band(self):
        self.assertEqual(c.hole_process(8.0, 0.10), "drill")
        self.assertEqual(c.hole_process(8.0, 0.05), "drill")
        self.assertEqual(c.hole_process(8.0, 0.01), "ream")      # +/-0.01 on Ø8 is a reamed H7-class hole
        self.assertEqual(c.hole_process(8.0, 0.005), "bore")     # band 10 um is IT6 at Ø8
        self.assertEqual(c.hole_process(8.0, 0.002), "secondary")

    def test_tight_part_tier_reams_a_small_hole_and_does_not_also_bore_it(self):
        part = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (c.Hole(8.0, 16.0),), 40, 200.0)
        h = total(part, tier="tight")["holes"][0]
        names = [o["op"] for o in h["operations"]]
        self.assertEqual(h["process"], "ream")
        self.assertIn("ream", names)
        self.assertNotIn("finish bore", names)

    def test_a_larger_hole_at_the_same_tolerance_needs_boring(self):
        part = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (c.Hole(25.0, 16.0),), 40, 200.0)
        self.assertEqual(total(part, tier="tight")["holes"][0]["process"], "bore")

    def test_each_hole_uses_its_own_tolerance(self):
        part = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0),
                              (c.Hole(8.0, 16.0, tolerance_mm=0.10), c.Hole(8.0, 16.0, tolerance_mm=0.01)), 40, 200.0)
        procs = [h["process"] for h in total(part)["holes"]]
        self.assertEqual(procs, ["drill", "ream"])

    def test_hole_tolerance_mm_beats_its_tier_and_the_part_tier(self):
        part = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (c.Hole(8.0, 16.0, "tight", 0.10),), 40, 200.0)
        self.assertEqual(total(part, tier="tight")["holes"][0]["process"], "drill")

    def test_feature_scope_stops_the_part_tier_scaling_other_features(self):
        base = dict(volume_cm3=80.0, surface_area_cm2=300.0, bbox_cm=(10.0, 8.0, 4.0), face_count=40, planar_area_cm2=200.0)
        part_scope = c.PartFeatures(holes=(c.Hole(8.0, 16.0),), **base)
        feat_scope = c.PartFeatures(holes=(c.Hole(8.0, 16.0),), tolerance_scope="feature", **base)
        fin = lambda r: next(l for l in r["lines"] if l["name"] == "Finishing")["minutes"]
        self.assertAlmostEqual(fin(total(part_scope, tier="tight")) / fin(total(feat_scope, tier="tight")), 2.0, places=3)

    def test_confirmed_hole_tolerance_switches_to_feature_scope(self):
        base = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (c.Hole(8.0, 16.0),), 40, 200.0)
        rep = apply_requirements(base, [{"type": "hole", "diameter_mm": 8.0, "tolerance_mm": 0.01, "confirmed": True}])
        self.assertEqual(rep.features.tolerance_scope, "feature")
        self.assertEqual(rep.features.holes[0].tolerance_mm, 0.01)

    def test_dimension_tolerance_applies_to_its_own_area_only(self):
        base = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), 40, 200.0)
        tight_face = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), 40, 200.0, dimensions=(c.Dimension(10.0, 0.01, "datum"),),
                                    tolerance_scope="feature")
        fin = lambda r: next(l for l in r["lines"] if l["name"] == "Finishing")["minutes"]
        extra = fin(total(tight_face)) - fin(total(base))
        self.assertGreater(extra, 0.0)
        whole_part = fin(total(base, tier="tight")) - fin(total(base))
        self.assertLess(extra, 0.2 * whole_part)  # 10 of 300 cm2 costs far less than the whole part at tight

    def test_dimension_tighter_than_milling_is_flagged(self):
        part = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), 40, 200.0, dimensions=(c.Dimension(5.0, 0.005, "bore seat"),))
        r = total(part)
        self.assertTrue(r["dimensions"][0]["needs_secondary"])
        self.assertTrue(any("grinding" in a for a in r["assumptions"]))

    def test_ra_at_or_above_the_standard_finish_costs_nothing(self):
        fin = lambda ra: next(l for l in total(c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0), (), 40, 100.0, (), ra))["lines"]
                              if l["name"] == "Finishing")["minutes"]
        self.assertEqual(fin(3.2), fin(None))
        self.assertEqual(fin(6.3), fin(None))
        self.assertGreater(fin(1.6), fin(None))
        self.assertGreater(fin(0.8), fin(1.6))

    def test_curved_stepover_scales_with_root_of_ra(self):
        m = c.MachineSpec()
        r16 = c._finish_requirement(1.6, m, 10.0)["curved_ratio"]
        r08 = c._finish_requirement(0.8, m, 10.0)["curved_ratio"]
        self.assertAlmostEqual(r16 / m.curved_stepover_ratio, math.sqrt(0.5), places=6)
        self.assertAlmostEqual(r08 / m.curved_stepover_ratio, 0.5, places=6)


class InspectionBurdenTests(unittest.TestCase):
    def test_no_toleranced_features_means_no_uplift(self):
        b = c.feature_tolerance_burden({})
        self.assertEqual((b["inspection_multiplier"], b["lead_time_add_days"]), (1.0, 0.0))

    def test_one_feature_is_a_share_of_the_whole_part_uplift(self):
        b = c.feature_tolerance_burden({"tight": 1})
        self.assertAlmostEqual(b["inspection_multiplier"], 1.0 + 1.5 / 8)
        self.assertAlmostEqual(b["lead_time_add_days"], 1.5 / 8)

    def test_many_features_reach_but_never_exceed_the_whole_part_figure(self):
        self.assertAlmostEqual(c.feature_tolerance_burden({"tight": 8})["inspection_multiplier"], 2.5)
        self.assertAlmostEqual(c.feature_tolerance_burden({"tight": 50, "precision": 50})["inspection_multiplier"], 2.5)
        self.assertAlmostEqual(c.feature_tolerance_burden({"tight": 50, "precision": 50})["lead_time_add_days"], 1.5)

    def test_more_or_tighter_features_never_cost_less(self):
        vals = [c.feature_tolerance_burden(k)["inspection_multiplier"]
                for k in ({}, {"precision": 1}, {"precision": 3}, {"precision": 3, "tight": 1}, {"tight": 6})]
        self.assertEqual(vals, sorted(vals))

    def test_classes_count_reamed_holes_as_precision_and_bored_as_tight(self):
        part = c.PartFeatures(80.0, 300.0, (10.0, 8.0, 4.0),
                              (c.Hole(8.0, 16.0, tolerance_mm=0.01), c.Hole(25.0, 16.0, tolerance_mm=0.01), c.Hole(6.0, 12.0)),
                              40, 200.0, tolerance_scope="feature")
        r = total(part)
        self.assertEqual(r["tolerance_classes"], {"precision": 1, "tight": 1})
        self.assertEqual(r["tolerance_scope"], "feature")


class ScrapDriverTests(unittest.TestCase):
    def p(self, **kw):
        return sc.scrap_probability("aluminum", "general", **kw)["probability"]

    def test_short_runs_scrap_more_per_piece(self):
        self.assertGreater(self.p(quantity=1), self.p(quantity=10))
        self.assertGreater(self.p(quantity=10), self.p(quantity=100))
        self.assertGreater(self.p(quantity=100), self.p(quantity=10000) - 1e-12)

    def test_first_run_factor_is_two_at_one_piece(self):
        r = sc.scrap_probability("aluminum", "general", quantity=1)
        self.assertAlmostEqual(r["first_run_factor"], 2.0)
        self.assertAlmostEqual(r["probability"], 2.0 * r["steady_state_probability"], places=4)

    def test_more_machine_time_more_scrap(self):
        self.assertGreater(self.p(cycle_hours=8.0), self.p(cycle_hours=0.5))
        self.assertGreater(self.p(cycle_hours=0.5), self.p(cycle_hours=0.0))

    def test_stress_release_only_above_the_threshold(self):
        self.assertEqual(self.p(removal_fraction=0.4), self.p())
        self.assertGreater(self.p(removal_fraction=0.9), self.p(removal_fraction=0.6))

    def test_warp_prone_skips_stress_release_to_avoid_double_charge(self):
        a = sc.scrap_probability("aluminum", "general", removal_fraction=0.95, warp_prone=True)["probability"]
        self.assertEqual(a, self.p())

    def test_complexity_raises_scrap_monotonically(self):
        self.assertLess(self.p(complexity_norm=0.0), self.p(complexity_norm=0.5))
        self.assertLess(self.p(complexity_norm=0.5), self.p(complexity_norm=1.0))
        self.assertEqual(self.p(complexity_norm=1.0), self.p(complexity_norm=5.0))

    def test_per_feature_tolerances_replace_the_part_tier(self):
        by_tier = sc.scrap_probability("aluminum", "tight")["probability"]
        one_reamed = sc.scrap_probability("aluminum", "tight", tolerance_classes={"precision": 1, "tight": 0})["probability"]
        none = sc.scrap_probability("aluminum", "tight", tolerance_classes={})["probability"]
        self.assertLess(none, one_reamed)
        self.assertLess(one_reamed, by_tier)

    def test_independent_risks_never_sum_past_one(self):
        r = sc.scrap_probability("titanium", "tight", 8, 1.0, 20, 50, quantity=1, complexity_norm=1.0,
                                 removal_fraction=1.0, cycle_hours=200.0)
        self.assertLessEqual(r["probability"], sc.SCRAP_COEFFICIENTS["max"])
        self.assertTrue(r["capped"])

    def test_the_cnc_cookbook_default_is_reported_for_comparison_only(self):
        self.assertEqual(sc.scrap_probability("aluminum", "general")["reference_cnc_cookbook_default"], 0.05)


if __name__ == "__main__":
    unittest.main()
