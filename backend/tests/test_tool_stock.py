import unittest

from app.services.tool_stock import job_effect, stock_status


class StockStatusTests(unittest.TestCase):
    def test_fresh_tool_has_full_life(self):
        s = stock_status(2, 90, 2, 0)          # 2 units x 3 grinds x 90 min
        self.assertEqual(s["total_life_min"], 540.0)
        self.assertEqual(s["remaining_min"], 540.0)
        self.assertEqual(s["state"], "ok")
        self.assertEqual(s["units_to_buy"], 0)

    def test_partial_use_reports_pending_grind_and_regrinds(self):
        s = stock_status(1, 90, 2, 100)        # one full grind used, 10 min into the second
        self.assertEqual(s["remaining_min"], 170.0)
        self.assertEqual(s["regrinds_done"], 1)
        self.assertEqual(s["pending_this_grind_min"], 80.0)

    def test_low_and_out(self):
        self.assertEqual(stock_status(1, 100, 0, 85)["state"], "low")
        out = stock_status(1, 100, 0, 130)
        self.assertEqual(out["state"], "out")
        self.assertEqual(out["remaining_min"], 0.0)
        self.assertEqual(out["units_to_buy"], 1)   # 130 min needs 2 units, one on hand

    def test_no_stock_but_used_needs_buying(self):
        s = stock_status(0, 60, 1, 30)
        self.assertEqual(s["state"], "out")
        self.assertEqual(s["units_to_buy"], 1)

    def test_job_effect(self):
        self.assertEqual(job_effect(50, 80), {"covered_by_stock_min": 50.0, "shortfall_min": 30.0, "remaining_after_min": 0.0})
        self.assertEqual(job_effect(200, 80)["remaining_after_min"], 120.0)


if __name__ == "__main__":
    unittest.main()
