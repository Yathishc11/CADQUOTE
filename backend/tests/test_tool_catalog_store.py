import importlib.util
import unittest

from app.services.tooling import DB_SOURCE, get_catalog, load_catalog, set_db_catalog

HAVE = importlib.util.find_spec("sqlalchemy") is not None
SAMPLE = "data/tool_catalog_template.csv"


class DbSourceTests(unittest.TestCase):
    def tearDown(self):
        set_db_catalog(None)

    def test_empty_database_library_is_none(self):
        set_db_catalog(None)
        self.assertIsNone(get_catalog(DB_SOURCE))

    def test_loaded_library_is_served_for_db_source(self):
        tools = load_catalog(SAMPLE)
        set_db_catalog(tools)
        self.assertEqual(len(get_catalog(DB_SOURCE)), len(tools))


@unittest.skipUnless(HAVE, "app dependencies not installed")
class RoundTripTests(unittest.TestCase):
    def test_every_tool_survives_a_trip_through_the_table_row(self):
        from app.services.tool_catalog_store import entry_to_spec, spec_to_entry
        for t in load_catalog(SAMPLE):
            self.assertEqual(entry_to_spec(spec_to_entry(t)), t)


if __name__ == "__main__":
    unittest.main()
