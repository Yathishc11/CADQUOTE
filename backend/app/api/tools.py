"""Tool library: browse tools by size and see where data is missing."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import get_current_user
from app.core.config import settings
from app.models.models import User
from app.services.tooling import CatalogError, get_catalog, search_tools, coverage_report

router = APIRouter(prefix="/tools", tags=["tools"])


def _catalog():
    try:
        cat = get_catalog(getattr(settings, "TOOL_CATALOG_PATH", "") or getattr(settings, "TOOL_LIBRARY_PATH", ""))
    except CatalogError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    if cat is None:
        raise HTTPException(status_code=404, detail="No tool library is configured (TOOL_CATALOG_PATH is empty).")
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
