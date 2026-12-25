"""Tests for calibration (services/calibration.py) and the cutting-model config loader.

    cd backend && python3 -m unittest tests.test_calibration -v

The central test builds "timed parts" from a machine whose efficiencies we know,
then checks the fitter recovers them. With exact data it must recover them
closely; with noise it must still land near them and improve on the defaults.
"""
import json
import math
import os
import tempfile
import unittest
from dataclasses import replace

from app.services import calibration as cal
from app.services import cutting as c

# A low-power machine makes roughing a large share of the time, so every knob is identifiable.
# (On the default 7.5 kW machine finishing is ~90 % of the model's time; see
# test_roughing_is_not_identifiable_on_a_normal_machine.)
BASE = c.ModelConfig(c.CUTTING_DATA, replace(c.MachineSpec(), spindle_kw=1.0))
TRUTH = replace(BASE.machine, toolpath_efficiency=0.30, finish_efficiency=0.55, face_overhead_min=0.04)

# (bbox cm, fill fraction, faces, holes, material, tolerance)
SPECS = [
    ((20, 12, 8), 0.35, 80, [(8.5, 20), (9, 30)], "steel", "general"),
    ((25, 15, 10), 0.30, 150, [(6.8, 15)] * 4, "stainless", "general"),
    ((10, 8, 5), 0.45, 40, [(5, 12)] * 2, "aluminum", "precision"),
    ((30, 20, 6), 0.25, 220, [(10.2, 14)] * 6 + [(6, 40)] * 3, "steel", "general"),
    ((12, 12, 12), 0.50, 60, [], "titanium", "general"),
    ((18, 9, 7), 0.40, 95, [(9, 28)] * 3, "stainless", "tight"),
    ((40, 25, 12), 0.20, 300, [(6.8, 18)] * 8 + [(12, 30)] * 2, "steel", "general"),
    ((8, 6, 4), 0.55, 30, [(3.3, 8)] * 2, "aluminum", "general"),
    ((22, 14, 9), 0.33, 110, [(25, 20)], "steel", "precision"),
    ((15, 15, 15), 0.42, 70, [(8, 45)] * 2, "stainless", "general"),
    ((35, 18, 8), 0.28, 180, [(9, 16)] * 5, "titanium", "general"),
    ((14, 10, 6), 0.38, 50, [(4.2, 10)] * 4, "aluminum", "general"),
]


def feats(spec):
    (bx, by, bz), fill, faces, holes, _, _ = spec
    box = bx * by * bz
    area = 2 * (bx * by + by * bz + bx * bz) * (1 + 3 * (1 - fill))
    return c.PartFeatures(box * fill, area, (bx, by, bz), tuple(c.Hole(d, z) for d, z in holes), faces)


def timed_parts(machine=TRUTH, noise=0.0):
    out = []
    for i, spec in enumerate(SPECS):
        f = feats(spec)
        t = c.estimate_cycle(f, spec[4], machine, spec[5])["total_min"]
        out.append(cal.Sample(f"P{i}", spec[4], f, spec[5], t * (1 + noise * math.sin(3 * i + 1))))
    return out


class FitTests(unittest.TestCase):
    def test_recovers_known_parameters_from_exact_data(self):
        r = cal.fit(timed_parts(), BASE)
        self.assertAlmostEqual(r.toolpath_efficiency, 0.30, delta=0.005)
        self.assertAlmostEqual(r.finish_efficiency, 0.55, delta=0.01)
        self.assertAlmostEqual(r.face_overhead_min, 0.04, delta=0.002)
        self.assertEqual(set(r.fitted), {"rough", "finish", "faces"})
        self.assertLess(r.after["mape_pct"], 0.5)

    def test_noisy_data_still_lands_near_truth_and_improves_on_defaults(self):
        r = cal.fit(timed_parts(noise=0.05), BASE)
        self.assertAlmostEqual(r.toolpath_efficiency, 0.30, delta=0.08)
        self.assertAlmostEqual(r.finish_efficiency, 0.55, delta=0.12)
        self.assertLess(r.after["mape_pct"], r.before["mape_pct"])
        self.assertLess(r.after["mape_pct"], 10.0)

    def test_fitted_values_are_physically_bounded(self):
        r = cal.fit(timed_parts(noise=0.08), BASE)
        self.assertTrue(0.02 <= r.toolpath_efficiency <= 1.0)
        self.assertTrue(0.02 <= r.finish_efficiency <= 1.0)
        self.assertGreaterEqual(r.face_overhead_min, 0.0)

    def test_too_few_samples_is_refused(self):
        with self.assertRaises(cal.CalibrationError):
            cal.fit(timed_parts()[: cal.MIN_SAMPLES - 1], BASE)

    def test_unidentifiable_knob_keeps_its_value_and_says_so(self):
        # Near-solid plates: almost nothing to rough, so roughing efficiency cannot be fitted.
        plates = []
        for i in range(8):
            spec = ((10 + i, 8, 1.0), 0.98, 10 + 3 * i, [], "aluminum", "general")
            f = feats(spec)
            plates.append(cal.Sample(f"plate{i}", "aluminum", f, "general",
                                     c.estimate_cycle(f, "aluminum", TRUTH, "general")["total_min"]))
        r = cal.fit(plates)
        self.assertNotIn("rough", r.fitted)
        self.assertEqual(r.toolpath_efficiency, c.MachineSpec().toolpath_efficiency)
        self.assertTrue(any("roughing" in n for n in r.notes))

    def test_actuals_faster_than_ideal_are_flagged_not_hidden(self):
        # Times far below the physical ideal: efficiency pins at 100 % and the fit says so.
        fast = [cal.Sample(s.part_id, s.material, s.features, s.tolerance_tier, 0.05) for s in timed_parts()]
        r = cal.fit(fast, BASE)
        self.assertTrue(any("100 %" in n or "Not enough" in n for n in r.notes))

    def test_roughing_is_not_identifiable_on_a_normal_machine(self):
        # Documents a real finding about the model: with default cutting data, finishing
        # swamps roughing, so roughing efficiency cannot be fitted from these parts.
        default_parts = timed_parts(machine=replace(c.MachineSpec(), toolpath_efficiency=0.30,
                                                    finish_efficiency=0.55, face_overhead_min=0.04))
        r = cal.fit(default_parts)
        self.assertNotIn("rough", r.fitted)
        self.assertIn("finish", r.fitted)
        finishing = [l["minutes"] for p in default_parts[:3]
                     for l in c.estimate_cycle(p.features, p.material, TRUTH, p.tolerance_tier)["lines"] if l["name"] == "Finishing"]
        self.assertTrue(all(m > 0 for m in finishing))

    def test_error_metrics(self):
        m = cal._metrics([10, 20, 30, 40], [10, 20, 30, 80])
        self.assertEqual(m["within_25_pct"], 75.0)
        self.assertEqual(m["median_ratio"], 1.0)
        self.assertEqual(m["mape_pct"], 12.5)


class CsvTests(unittest.TestCase):
    HEADER = ",".join(cal.SAMPLE_COLUMNS)

    def write(self, text):
        fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
        fh.write(text)
        fh.close()
        self.addCleanup(os.unlink, fh.name)
        return fh.name

    def test_parses_holes_with_and_without_depth(self):
        path = self.write(f"{self.HEADER}\nA,Steel,50,120,10,8,4,60,tight,6.8x15;9,42.5\n")
        s = cal.read_samples(path)[0]
        self.assertEqual(s.material, "steel")
        self.assertEqual(s.features.holes, (c.Hole(6.8, 15.0), c.Hole(9.0, None)))
        self.assertEqual(s.tolerance_tier, "tight")
        self.assertEqual(s.features.face_count, 60)

    def test_blank_face_count_and_holes_are_allowed(self):
        path = self.write(f"{self.HEADER}\nA,aluminum,5,30,4,3,2,,general,,12\n")
        s = cal.read_samples(path)[0]
        self.assertIsNone(s.features.face_count)
        self.assertEqual(s.features.holes, ())

    def test_rejects_missing_columns_bad_holes_and_non_positive_times(self):
        with self.assertRaises(cal.CalibrationError):
            cal.read_samples(self.write("part_id,material\nA,steel\n"))
        with self.assertRaises(cal.CalibrationError):
            cal.read_samples(self.write(f"{self.HEADER}\nA,steel,5,30,4,3,2,5,general,sixmm,12\n"))
        with self.assertRaises(cal.CalibrationError):
            cal.read_samples(self.write(f"{self.HEADER}\nA,steel,5,30,4,3,2,5,general,,0\n"))

    def test_command_line_end_to_end(self):
        rows = [self.HEADER]
        for s in timed_parts():
            holes = ";".join(f"{h.diameter_mm}x{h.depth_mm}" for h in s.features.holes)
            b = s.features.bbox_cm
            rows.append(f"{s.part_id},{s.material},{s.features.volume_cm3},{s.features.surface_area_cm2},"
                        f"{b[0]},{b[1]},{b[2]},{s.features.face_count},{s.tolerance_tier},{holes},{s.actual_min}")
        out = tempfile.mktemp(suffix=".json")
        self.addCleanup(lambda: os.path.exists(out) and os.unlink(out))
        base = self.write(json.dumps({"machine": {"spindle_kw": 1.0}}))
        self.assertEqual(cal.main([self.write("\n".join(rows) + "\n"), "--base", base, "--out", out]), 0)
        cfg = c.get_config(out)  # the written file must load back
        self.assertAlmostEqual(cfg.machine.toolpath_efficiency, 0.30, delta=0.01)
        self.assertGreater(cfg.provenance["n_samples"], 5)
        self.assertEqual(cal.main([self.write("nope\n")]), 2)


class ConfigTests(unittest.TestCase):
    GOOD = {"vc_rough": 200, "vc_finish": 250, "fz_rough_per_mm": 0.01, "vc_drill": 90,
            "fn_drill_per_mm": 0.02, "kc": 900, "flutes": 3, "source": "Test catalogue p.1", "status": "verified"}

    def test_defaults_when_no_path(self):
        self.assertIs(c.get_config(None), c.DEFAULT_CONFIG)

    def test_partial_machine_overrides_keep_other_defaults(self):
        cfg = c.parse_config({"machine": {"spindle_kw": 15}})
        self.assertEqual(cfg.machine.spindle_kw, 15.0)
        self.assertEqual(cfg.machine.max_rpm, c.MachineSpec().max_rpm)

    def test_catalogue_entry_replaces_the_builtin_and_is_reported(self):
        cfg = c.parse_config({"cutting_data": {"aluminum": self.GOOD}})
        self.assertEqual(cfg.cutting_data["aluminum"].kc, 900.0)
        self.assertIn("steel", cfg.cutting_data)  # other materials untouched
        part = c.PartFeatures(10.0, 60.0, (5.0, 4.0, 2.0))
        r = c.estimate_cycle(part, "aluminum", cfg.machine, data=cfg.cutting_data)
        self.assertEqual(r["calibration"]["cutting_data_source"], "Test catalogue p.1")
        self.assertEqual(r["calibration"]["cutting_data_status"], "verified")

    def test_changing_cutting_data_changes_the_estimate(self):
        part = c.PartFeatures(10.0, 60.0, (5.0, 4.0, 2.0))
        slow = c.parse_config({"cutting_data": {"aluminum": {**self.GOOD, "vc_rough": 50, "vc_finish": 50}}})
        base = c.estimate_cycle(part, "aluminum")["total_min"]
        self.assertGreater(c.estimate_cycle(part, "aluminum", slow.machine, data=slow.cutting_data)["total_min"], base)

    def test_invalid_configs_are_rejected_loudly(self):
        bad = [
            {"machine": {"spindle_kw": -1}},
            {"machine": {"toolpath_efficiency": 1.5}},
            {"machine": {"warp_drive": 9}},
            {"machine": {"spindle_kw": True}},
            {"cutting_data": {"aluminum": {**self.GOOD, "kc": 0}}},
            {"cutting_data": {"aluminum": {**self.GOOD, "flutes": True}}},
            {"cutting_data": {"aluminum": {**self.GOOD, "status": "probably"}}},
            {"cutting_data": {"aluminum": "fast"}},
            [],
        ]
        for raw in bad:
            with self.assertRaises(c.ConfigError, msg=str(raw)):
                c.parse_config(raw)

    def test_missing_or_corrupt_file_raises_instead_of_falling_back(self):
        with self.assertRaises(c.ConfigError):
            c.get_config("/nonexistent/model.json")
        fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        fh.write("{not json")
        fh.close()
        self.addCleanup(os.unlink, fh.name)
        with self.assertRaises(c.ConfigError):
            c.get_config(fh.name)

    def test_file_is_reloaded_when_it_changes(self):
        fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"machine": {"spindle_kw": 10}}, fh)
        fh.close()
        self.addCleanup(os.unlink, fh.name)
        self.assertEqual(c.get_config(fh.name).machine.spindle_kw, 10.0)
        with open(fh.name, "w") as f:
            json.dump({"machine": {"spindle_kw": 22}}, f)
        os.utime(fh.name, (os.path.getmtime(fh.name) + 5, os.path.getmtime(fh.name) + 5))
        self.assertEqual(c.get_config(fh.name).machine.spindle_kw, 22.0)

    def test_face_overhead_adds_a_labelled_line(self):
        part = c.PartFeatures(10.0, 60.0, (5.0, 4.0, 2.0), face_count=50)
        m = replace(c.MachineSpec(), face_overhead_min=0.04)
        lines = {l["name"]: l["minutes"] for l in c.estimate_cycle(part, "steel", m)["lines"]}
        self.assertAlmostEqual(lines["Feature overhead"], 2.0)


if __name__ == "__main__":
    unittest.main()
