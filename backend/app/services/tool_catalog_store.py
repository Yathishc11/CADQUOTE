"""Read and write the shared tool library (table ``tool_catalog``) and keep the in-memory copy fresh."""
from __future__ import annotations

import time
from typing import List, Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import ToolCatalogEntry
from app.services.tooling import ToolSpec, set_db_catalog

_loaded_at = 0.0
_COLUMNS = ("tool_id", "supplier", "series", "kind", "diameter_mm", "thread", "flutes", "coating",
            "price_inr", "life_min", "source", "status", "pack_qty", "edges_per_insert", "regrinds",
            "regrind_cost_inr", "dia_min_mm", "dia_max_mm")


def entry_to_spec(e: ToolCatalogEntry) -> ToolSpec:
    return ToolSpec(
        tool_id=e.tool_id, supplier=e.supplier, series=e.series or "", kind=e.kind,
        diameter_mm=e.diameter_mm, thread=e.thread or "", flutes=e.flutes, coating=e.coating or "",
        iso_groups=tuple(g for g in (e.iso_groups or "").split(";") if g),
        price_inr=e.price_inr, life_min=e.life_min, source=e.source, status=e.status,
        pack_qty=e.pack_qty, edges_per_insert=e.edges_per_insert, regrinds=e.regrinds,
        regrind_cost_inr=e.regrind_cost_inr, dia_min_mm=e.dia_min_mm, dia_max_mm=e.dia_max_mm,
    )


def spec_to_entry(t: ToolSpec) -> ToolCatalogEntry:
    return ToolCatalogEntry(**{c: getattr(t, c) for c in _COLUMNS}, iso_groups=";".join(t.iso_groups))


async def refresh_db_catalog(db: AsyncSession) -> int:
    """Load the library from the database into memory; returns the number of tools."""
    global _loaded_at
    rows = (await db.execute(select(ToolCatalogEntry))).scalars().all()
    specs: List[ToolSpec] = [entry_to_spec(r) for r in rows]
    set_db_catalog(specs)
    _loaded_at = time.monotonic()
    return len(specs)


async def ensure_db_catalog(db: AsyncSession, max_age_s: float = 60.0) -> None:
    """Refresh the in-memory library at most once a minute, so a change reaches every worker."""
    if time.monotonic() - _loaded_at > max_age_s:
        await refresh_db_catalog(db)


async def replace_catalog(db: AsyncSession, specs: Sequence[ToolSpec]) -> int:
    """Replace the whole library with ``specs`` in one transaction."""
    await db.execute(delete(ToolCatalogEntry))
    for t in specs:
        db.add(spec_to_entry(t))
    await db.commit()
    return await refresh_db_catalog(db)
