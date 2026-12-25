"""Tool-usage table: recorded per quote, revisions replace earlier rows, forecast reads it back."""
import asyncio
import unittest
import uuid

try:
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker
    import aiosqlite  # noqa: F401
    from app.models.models import ToolUsage
    from app.services.tool_usage_store import ledger_forecast, record_quote_usage
    HAVE_DB = True
except ImportError:  # the stdlib-only test environment has no SQLAlchemy
    HAVE_DB = False


def usage(tool_id, minutes):
    return {"tool_id": tool_id, "supplier": "A", "kind": "drill", "minutes": minutes, "life_min": 30.0,
            "price_per_life_inr": 300.0, "regrinds": 0, "price_each_inr": 900.0,
            "regrind_cost_inr": 0.0, "edges_per_insert": 1}


@unittest.skipUnless(HAVE_DB, "SQLAlchemy/aiosqlite not installed")
class UsageStoreTests(unittest.TestCase):
    def test_record_supersede_forecast(self):
        async def run():
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            async with engine.begin() as conn:
                await conn.run_sync(lambda c: ToolUsage.__table__.create(c))
            Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            root, v1, v2, user = (uuid.uuid4() for _ in range(4))
            async with Session() as db:
                await record_quote_usage(db, quote_id=v1, root_id=root, user_id=user,
                                         lines=[{"cad_file_id": None, "usage": [usage("d1", 60.0)]}])
                await db.commit()
                f = await ledger_forecast(db)
                self.assertEqual((f["quotes"], f["tools"][0]["lives"]), (1, 2.0))
                # a revision of the same quote replaces the first version's rows
                await record_quote_usage(db, quote_id=v2, root_id=root, user_id=user,
                                         lines=[{"cad_file_id": None, "usage": [usage("d1", 30.0)]}])
                await db.commit()
                f = await ledger_forecast(db)
                self.assertEqual((f["quotes"], f["tools"][0]["lives"], f["tools"][0]["tools_to_buy"]), (1, 1.0, 1))
            await engine.dispose()
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
