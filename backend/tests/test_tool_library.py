import unittest

from app.services.tooling import parse_catalog, search_tools, coverage_report


def _t(tid, kind, dia, iso="P", price=1000, life=60):
    return dict(tool_id=tid, supplier="S", series="x", kind=kind, diameter_mm=str(dia), thread="",
                flutes="", coating="", iso_groups=iso, price_inr=str(price), life_min=str(life),
                source="s", status="unverified")


class ToolLibraryTests(unittest.TestCase):
    def setUp(self):
        self.cat = parse_catalog([_t("a", "drill", 6), _t("b", "drill", 6, price=500), _t("c", "end mill", 12, iso="N")])

    def test_sorted_cheapest_first(self):
        r = search_tools(self.cat, "drill", 6, "steel")
        self.assertEqual([t["tool_id"] for t in r["tools"]], ["b", "a"])

    def test_missing_is_reported(self):
        r = search_tools(self.cat, "drill", 20, "steel")
        self.assertFalse(r["found"])
        self.assertIn("No drill data", r["message"])
        self.assertTrue(r["nearest"])

    def test_material_filter(self):
        self.assertFalse(search_tools(self.cat, "end mill", 12, "steel")["found"])
        self.assertTrue(search_tools(self.cat, "end mill", 12, "aluminum")["found"])

    def test_bad_kind(self):
        with self.assertRaises(ValueError):
            search_tools(self.cat, "saw", 6)

    def test_coverage_lists_gaps(self):
        gaps = coverage_report(self.cat)
        self.assertIn({"kind": "drill", "material": "steel", "diameter_mm": 3.0}, gaps)
        self.assertNotIn({"kind": "drill", "material": "steel", "diameter_mm": 6.0}, gaps)


if __name__ == "__main__":
    unittest.main()


class SelectionPricingTests(unittest.TestCase):
    def setUp(self):
        from app.services.tooling import cost_tool_list
        self.cost = cost_tool_list
        # a: cheap, short life; b: pricier but long life and reground twice
        self.cat = parse_catalog([
            dict(_t("a", "end mill", 12), price_inr="1000", life_min="50"),
            dict(_t("b", "end mill", 12), price_inr="3000", life_min="100", regrinds="2", regrind_cost_inr="300"),
        ])
        self.use = [{"kind": "end mill", "diameter_mm": 12, "minutes": 100}]

    def test_selection_changes_price_by_life_and_regrinds(self):
        a = self.cost(self.use, self.cat, "steel", 100, mode="average", selections={"end mill:12": "a"})
        b = self.cost(self.use, self.cat, "steel", 100, mode="average", selections={"end mill:12": "b"})
        self.assertAlmostEqual(a["per_part_inr"], 100 / 50 * 1000)
        # (3000 + 2*300) / 3 = 1200 per 100 min of life
        self.assertAlmostEqual(b["per_part_inr"], 1200.0)
        self.assertEqual(a["lines"][0]["basis"], "selected")

    def test_no_selection_keeps_average(self):
        r = self.cost(self.use, self.cat, "steel", 100, mode="average")
        self.assertEqual(r["lines"][0]["basis"], "feature_average")

    def test_unknown_selection_falls_back(self):
        r = self.cost(self.use, self.cat, "steel", 100, mode="average", selections={"end mill:12": "zzz"})
        self.assertEqual(r["lines"][0]["basis"], "feature_average")
