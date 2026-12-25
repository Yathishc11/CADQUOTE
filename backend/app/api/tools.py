"""Tool library: browse tools by size and see where data is missing."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.models.models import User
from app.services.tool_catalog_store import ensure_db_catalog
from app.services.tool_usage_store import remove_stock, set_stock, stock_report
from app.services.tooling import CatalogError, get_catalog, search_tools, coverage_report

async def _fresh_catalog(db: AsyncSession = Depends(get_db)) -> None:
    """Keep the in-memory tool library in step with the database on every tools request."""
    await ensure_db_catalog(db)


router = APIRouter(prefix="/tools", tags=["tools"], dependencies=[Depends(_fresh_catalog)])


def _catalog():
    try:
        cat = get_catalog(getattr(settings, "TOOL_CATALOG_PATH", "") or getattr(settings, "TOOL_LIBRARY_PATH", ""))
    except CatalogError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    if cat is None:
        raise HTTPException(status_code=404, detail="The tool library is empty. Load it with: python -m app.manage import-tools <file.csv>")
    return cat


@router.get("/library")
async def library(
    kind: str = Query(..., description="end mill, drill, spot drill, tap, reamer, boring bar or insert"),
    diameter_mm: float = Query(..., gt=0, le=200),
    material: Optional[str] = Query(None, description="aluminum, steel, stainless, titanium, brass or plastic"),
    thread: str = "",
    supplier: str = "",
    _user: User = Depends(get_current_user),
):
    """Tools that fit the size, cheapest per cutting minute first. Says so when none exist."""
    try:
        return search_tools(_catalog(), kind, diameter_mm, material or "", thread, supplier)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/coverage")
async def coverage(_user: User = Depends(get_current_user)):
    """Kind / material / size combinations with no tool in the library."""
    cat = _catalog()
    gaps = coverage_report(cat)
    return {"tools_in_library": len(cat), "gap_count": len(gaps), "gaps": gaps}


class StockIn(BaseModel):
    tool_id: str = Field(min_length=1, max_length=120)
    supplier: str = Field(min_length=1, max_length=80)
    units_on_hand: int = Field(ge=0, le=100000)
    restart_life: bool = False  # true when new tools arrive or the count was reset


@router.get("/stock")
async def stock(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Tools this shop holds and the cutting life left on each, from its quotes' usage."""
    return {"tools": await stock_report(db, user.id, _catalog())}


@router.put("/stock")
async def put_stock(body: StockIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Set how many units of a library tool the shop holds."""
    if not any(t.tool_id == body.tool_id and t.supplier == body.supplier for t in _catalog()):
        raise HTTPException(status_code=404, detail="That tool is not in the tool library.")
    await set_stock(db, user.id, body.tool_id, body.supplier, body.units_on_hand, body.restart_life)
    return {"tools": await stock_report(db, user.id, _catalog())}


@router.delete("/stock")
async def delete_stock(tool_id: str, supplier: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await remove_stock(db, user.id, tool_id, supplier)
    return {"tools": await stock_report(db, user.id, _catalog())}
