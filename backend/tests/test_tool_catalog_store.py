import importlib.util
import unittest

from app.services.tooling import DB_SOURCE, get_catalog, set_db_catalog

HAVE = importlib.util.find_spec("sqlalchemy") is not None
ROWS = [
    {"tool_id": "T1", "supplier": "A", "series": "S1", "kind": "end mill", "diameter_mm": "12", "thread": "",
     "flutes": "4", "coating": "TiAlN", "iso_groups": "P;M", "price_inr": "3000", "life_min": "90",
     "source": "test", "status": "unverified", "regrinds": "2", "regrind_cost_inr": "300"},
    {"tool_id": "T2", "supplier": "B", "series": "S2", "kind": "drill", "diameter_mm": "8", "thread": "",
     "flutes": "", "coating": "", "iso_groups": "N", "price_inr": "900", "life_min": "60",
     "source": "test", "status": "unverified", "dia_min_mm": "6", "dia_max_mm": "10"},
]


def sample():
    from app.services.tooling import parse_catalog
    return parse_catalog(ROWS)


class DbSourceTests(unittest.TestCase):
    def tearDown(self):
        set_db_catalog(None)

    def test_empty_database_library_is_none(self):
        set_db_catalog(None)
        self.assertIsNone(get_catalog(DB_SOURCE))

    def test_loaded_library_is_served_for_db_source(self):
        tools = sample()
        set_db_catalog(tools)
        self.assertEqual(len(get_catalog(DB_SOURCE)), len(tools))


@unittest.skipUnless(HAVE, "app dependencies not installed")
class RoundTripTests(unittest.TestCase):
    def test_every_tool_survives_a_trip_through_the_table_row(self):
        from app.services.tool_catalog_store import entry_to_spec, spec_to_entry
        for t in sample():
            self.assertEqual(entry_to_spec(spec_to_entry(t)), t)


if __name__ == "__main__":
    unittest.main()
