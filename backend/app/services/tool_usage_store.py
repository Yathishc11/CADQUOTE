"""Persist and read the tool-life ledger (table ``tool_usage``)."""
from __future__ import annotations

import uuid
from typing import Any, Mapping, Sequence

from sqlalchemy import delete, func, select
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


async def stock_report(db: AsyncSession, user_id: uuid.UUID, catalog) -> list:
    """Each tool the shop holds, with the life left after its quotes' cutting minutes."""
    from app.models.models import ShopToolStock
    from app.services.tool_stock import stock_status

    specs = {(t.tool_id, t.supplier): t for t in catalog}
    rows = (await db.execute(select(ShopToolStock).where(ShopToolStock.user_id == user_id))).scalars().all()
    out = []
    for r in rows:
        used = (await db.execute(
            select(func.coalesce(func.sum(ToolUsage.minutes), 0.0)).where(
                ToolUsage.user_id == user_id, ToolUsage.tool_id == r.tool_id,
                ToolUsage.supplier == r.supplier, ToolUsage.created_at >= r.counted_from)
        )).scalar() or 0.0
        spec = specs.get((r.tool_id, r.supplier))
        if spec is None:
            out.append({"tool_id": r.tool_id, "supplier": r.supplier, "in_library": False,
                        "units_on_hand": r.units_on_hand, "used_min": round(float(used), 1)})
            continue
        s = stock_status(r.units_on_hand, spec.life_min, spec.regrinds, float(used))
        s.update({"tool_id": r.tool_id, "supplier": r.supplier, "series": spec.series, "kind": spec.kind,
                  "diameter_mm": spec.diameter_mm, "life_min": spec.life_min, "regrinds": spec.regrinds,
                  "counted_from": r.counted_from.isoformat(), "in_library": True})
        out.append(s)
    return out


async def set_stock(db: AsyncSession, user_id: uuid.UUID, tool_id: str, supplier: str,
                    units_on_hand: int, restart_life: bool) -> None:
    """Create or update a shop's units of a tool; ``restart_life`` ignores usage so far."""
    from datetime import datetime
    from app.models.models import ShopToolStock

    row = (await db.execute(select(ShopToolStock).where(
        ShopToolStock.user_id == user_id, ShopToolStock.tool_id == tool_id,
        ShopToolStock.supplier == supplier))).scalar_one_or_none()
    now = datetime.utcnow()
    if row is None:
        db.add(ShopToolStock(user_id=user_id, tool_id=tool_id, supplier=supplier,
                             units_on_hand=units_on_hand, counted_from=now))
    else:
        row.units_on_hand = units_on_hand
        if restart_life:
            row.counted_from = now
    await db.commit()


async def remove_stock(db: AsyncSession, user_id: uuid.UUID, tool_id: str, supplier: str) -> None:
    from app.models.models import ShopToolStock
    await db.execute(delete(ShopToolStock).where(
        ShopToolStock.user_id == user_id, ShopToolStock.tool_id == tool_id, ShopToolStock.supplier == supplier))
    await db.commit()
