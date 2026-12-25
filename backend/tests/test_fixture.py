import unittest

from app.services.fixture import fixture_hours

BASE = dict(setups=1, longest_cm=10, min_wall_mm=None, warp_prone=False,
            tolerance_tier="general", machine_type="3-axis", quantity=10)


def hours(**kw):
    return fixture_hours(**{**BASE, **kw})["hours"]


class FixtureHoursTests(unittest.TestCase):
    def test_simple_part_gets_base_only(self):
        self.assertEqual(hours(), 0.75)

    def test_more_setups_cost_more(self):
        self.assertLess(hours(setups=2), hours(setups=4))
        self.assertEqual(hours(setups=3), 0.75 + 2 * 0.5)

    def test_each_factor_adds_hours(self):
        base = hours()
        for kw in ({"longest_cm": 45}, {"min_wall_mm": 1.2}, {"warp_prone": True},
                   {"tolerance_tier": "precision"}, {"machine_type": "5-axis"}):
            self.assertGreater(hours(**kw), base, kw)

    def test_thick_wall_and_short_part_add_nothing(self):
        self.assertEqual(hours(min_wall_mm=5.0, longest_cm=12), hours())

    def test_one_off_is_cheaper_than_a_batch(self):
        self.assertLess(hours(quantity=1, setups=3), hours(quantity=10, setups=3))

    def test_bounded(self):
        worst = hours(setups=30, longest_cm=500, min_wall_mm=0.5, warp_prone=True,
                      tolerance_tier="precision", machine_type="5-axis")
        self.assertLessEqual(worst, 8.0)
        self.assertGreaterEqual(hours(quantity=1), 0.5)

    def test_breakdown_lists_terms(self):
        r = fixture_hours(**{**BASE, "setups": 3, "warp_prone": True})
        names = [t["term"] for t in r["terms"]]
        self.assertIn("warp risk", names)
        self.assertAlmostEqual(sum(t["hours"] for t in r["terms"]), r["subtotal_hours"], places=2)


if __name__ == "__main__":
    unittest.main()
