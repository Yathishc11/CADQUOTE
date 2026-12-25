"""Feature-average tool costing and the tool-life ledger."""
import unittest

from app.services import tooling as t
from app.services.tool_ledger import ToolLedger, usage_from_tool_list


def row(tool_id, supplier, kind, dia, price, life, groups="P", **extra):
    base = {"tool_id": tool_id, "supplier": supplier, "series": "s", "kind": kind, "diameter_mm": str(dia),
            "thread": "", "flutes": "", "coating": "", "iso_groups": groups, "price_inr": str(price),
            "life_min": str(life), "source": "test", "status": "unverified"}
    base.update(extra)
    return base


class AverageCostTests(unittest.TestCase):
    def test_each_supplier_counts_once_by_its_median(self):
        cat = t.parse_catalog([
            row("a1", "A", "drill", 10, 100, 10), row("a2", "A", "drill", 10, 200, 10), row("a3", "A", "drill", 10, 300, 10),
            row("b1", "B", "drill", 10, 1000, 10),
        ])
        r = t.average_tool_cost(cat, "drill", 10, "steel")
        # A median 20/min, B 100/min -> mean 60 (not the 4-row mean of 40)
        self.assertAlmostEqual(r["cost_per_min"], 60.0)
        self.assertEqual({m["supplier"] for m in r["suppliers"]}, {"A", "B"})
        self.assertEqual(r["tools_considered"], 4)
        self.assertAlmostEqual(r["min_cost_per_min"], 10.0)
        self.assertAlmostEqual(r["max_cost_per_min"], 100.0)

    def test_size_band_and_material_group(self):
        cat = t.parse_catalog([row("near", "A", "drill", 10.5, 100, 10), row("far", "A", "drill", 14, 9000, 10),
                               row("alu", "A", "drill", 10, 9000, 10, groups="N")])
        r = t.average_tool_cost(cat, "drill", 10, "steel")
        self.assertEqual([m["tool_id"] for m in r["suppliers"]], ["near"])
        self.assertIsNone(t.average_tool_cost(cat, "drill", 30, "steel"))

    def test_series_rows_serve_any_thread_and_spot_drills_ignore_size(self):
        cat = t.parse_catalog([
            row("tap", "M", "tap", 8, 600, 40, thread="ANY", dia_min_mm="3", dia_max_mm="24"),
            row("spot", "M", "spot drill", 8, 400, 60, dia_min_mm="3", dia_max_mm="12"),
        ])
        self.assertIsNotNone(t.average_tool_cost(cat, "tap", 6, "steel", "M6"))
        self.assertIsNotNone(t.average_tool_cost(cat, "spot drill", 0.0, "steel"))
        self.assertIsNone(t.average_tool_cost(cat, "tap", 6, "steel", ""))

    def test_regrinds_are_inside_the_average(self):
        plain = t.parse_catalog([row("p", "A", "drill", 10, 900, 30)])
        reground = t.parse_catalog([row("r", "A", "drill", 10, 900, 30, regrinds="2", regrind_cost_inr="300")])
        self.assertAlmostEqual(t.average_tool_cost(plain, "drill", 10, "steel")["cost_per_min"], 30.0)
        self.assertAlmostEqual(t.average_tool_cost(reground, "drill", 10, "steel")["cost_per_min"], 500 / 30)

    def test_cost_tool_list_average_mode(self):
        cat = t.parse_catalog([row("a", "A", "drill", 10, 300, 30), row("b", "B", "drill", 10, 900, 30)])
        uses = [{"kind": "drill", "diameter_mm": 10, "thread": "", "minutes": 3.0}]
        r = t.cost_tool_list(uses, cat, "steel", 150.0, mode="average")
        self.assertEqual(r["mode"], "average")
        self.assertAlmostEqual(r["per_part_inr"], 3.0 * (10.0 + 30.0) / 2, places=3)
        self.assertEqual(r["lines"][0]["basis"], "feature_average")
        self.assertEqual(r["coverage_pct"], 100.0)
        direct = t.cost_tool_list(uses, cat, "steel", 150.0)
        self.assertEqual(direct["mode"], "direct")
        self.assertAlmostEqual(direct["per_part_inr"], 3.0 * 10.0, places=3)
        with self.assertRaises(ValueError):
            t.cost_tool_list(uses, cat, "steel", 150.0, mode="cheapest")

    def test_range_columns_are_validated(self):
        with self.assertRaises(t.CatalogError):
            t.parse_catalog([row("x", "A", "tap", 8, 100, 10, thread="ANY", dia_min_mm="3")])
        with self.assertRaises(t.CatalogError):
            t.parse_catalog([row("x", "A", "tap", 8, 100, 10, thread="ANY", dia_min_mm="9", dia_max_mm="3")])


class LedgerTests(unittest.TestCase):
    def _list(self, cat, uses, mode):
        return t.cost_tool_list(uses, cat, "steel", 150.0, mode=mode)

    def test_solid_tool_lives_tools_and_regrinds(self):
        cat = t.parse_catalog([row("d", "A", "drill", 10, 900, 30, regrinds="2", regrind_cost_inr="300")])
        res = self._list(cat, [{"kind": "drill", "diameter_mm": 10, "thread": "", "minutes": 1.0}], "direct")
        led = ToolLedger()
        led.add(usage_from_tool_list(res, quantity=100))  # 100 min = 3.33 lives
        f = led.forecast()["tools"][0]
        self.assertAlmostEqual(f["lives"], 100 / 30, places=2)
        # 4 whole lives: ceil(4/3)=2 tools, 2 regrinds -> 2*900 + 2*300
        self.assertEqual((f["tools_to_buy"], f["regrinds_to_do"]), (2, 2))
        self.assertAlmostEqual(f["purchase_inr"], 2400.0)
        self.assertAlmostEqual(f["accrued_inr"], 100 / 30 * (900 + 600) / 3, places=1)

    def test_insert_edges(self):
        cat = t.parse_catalog([row("i", "A", "insert", 12, 1000, 10, pack_qty="10", edges_per_insert="2")])
        res = self._list(cat, [{"kind": "end mill", "diameter_mm": 12, "thread": "", "minutes": 1.0}], "direct")
        led = ToolLedger(); led.add(usage_from_tool_list(res, 50))  # 5 edge-lives
        f = led.forecast()["tools"][0]
        self.assertEqual((f["tools_to_buy"], f["regrinds_to_do"]), (3, 0))  # ceil(5/2) inserts at 100 each
        self.assertAlmostEqual(f["purchase_inr"], 300.0)

    def test_average_line_splits_over_suppliers_and_quotes_add_up(self):
        cat = t.parse_catalog([row("a", "A", "drill", 10, 300, 30), row("b", "B", "drill", 10, 900, 30)])
        res = self._list(cat, [{"kind": "drill", "diameter_mm": 10, "thread": "", "minutes": 3.0}], "average")
        led = ToolLedger()
        led.add(usage_from_tool_list(res, 1)); led.add(usage_from_tool_list(res, 1))
        by = led.forecast()["by_supplier"]
        self.assertEqual(set(by), {"A", "B"})
        total = led.forecast()
        self.assertAlmostEqual(total["accrued_inr"], 2 * res["per_part_inr"], places=1)


if __name__ == "__main__":
    unittest.main()
