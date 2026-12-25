"""Persist and read the tool-life ledger (table ``tool_usage``)."""
from __future__ import annotations

import uuid
from typing import Any, Mapping, Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import ToolUsage
from app.services.tool_ledger import ToolLedger

_FIELDS = ("tool_id", "supplier", "kind", "minutes", "life_min", "price_per_life_inr", "regrinds",
           "price_each_inr", "regrind_cost_inr", "edges_per_insert")


async def record_quote_usage(
    db: AsyncSession, *, quote_id: uuid.UUID, root_id: uuid.UUID, user_id: uuid.UUID,
    lines: Sequence[Mapping[str, Any]],
) -> int:
    """Store the usage of a quote's lines (each ``{"cad_file_id", "usage": [...]}``) and drop
    the rows of earlier versions of the same quote, so a revision is not counted twice."""
    await db.execute(delete(ToolUsage).where(ToolUsage.quote_root_id == root_id, ToolUsage.quote_id != quote_id))
    n = 0
    for line in lines:
        for u in line.get("usage") or []:
            db.add(ToolUsage(quote_id=quote_id, quote_root_id=root_id, user_id=user_id,
                             cad_file_id=line.get("cad_file_id"), **{k: u[k] for k in _FIELDS}))
            n += 1
    return n


async def ledger_forecast(db: AsyncSession) -> dict:
    """Forecast over every stored quote, assuming each converts to an order."""
    ledger = ToolLedger()
    rows = (await db.execute(select(ToolUsage))).scalars().all()
    ledger.add({k: getattr(r, k) for k in _FIELDS} for r in rows)
    out = ledger.forecast()
    out["quotes"] = len({r.quote_root_id for r in rows})
    return out
