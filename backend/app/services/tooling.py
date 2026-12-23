"""Tool catalogue, tool selection and tool-list costing.

The feature cycle model reports which tools a part needs and for how many
minutes each one cuts (``tool_uses``). This module turns that into money:

    cost of one tool use = cutting minutes / tool life (minutes) x tool price

using a catalogue the shop supplies (CSV, one row per tool). It is deliberately
plain: the catalogue is data, every row carries its source, and a tool the
catalogue cannot supply is reported as *unpriced* and costed at the legacy
per-hour wear rate instead of being silently free.

What it does NOT model: regrinding, insert indexing, breakage, tool-room
labour, or how life changes with the cutting speed actually used. ``life_min``
is whatever the shop or catalogue states for that tool in that material group.
Pure standard library.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

CATALOG_COLUMNS = (
    "tool_id", "supplier", "series", "kind", "diameter_mm", "thread", "flutes", "coating",
    "iso_groups", "price_inr", "life_min", "source", "status",
)
KINDS = ("end mill", "drill", "spot drill", "tap", "reamer", "boring bar")

# Material family used by the cutting model -> ISO group the catalogue rows are keyed by.
ISO_GROUP = {
    "aluminum": "N", "brass": "N", "plastic": "N",
    "steel": "P", "stainless": "M", "titanium": "S",
}

DIAMETER_MATCH_MM = 0.06  # a Ø6.8 hole is drilled by a Ø6.8 drill, not a Ø7


class CatalogError(ValueError):
    """The tool catalogue is unreadable or a row is invalid."""


@dataclass(frozen=True)
class ToolSpec:
    tool_id: str
    supplier: str
    series: str
    kind: str
    diameter_mm: float
    thread: str
    flutes: Optional[int]
    coating: str
    iso_groups: Tuple[str, ...]
    price_inr: float
    life_min: float
    source: str
    status: str  # "verified" only when someone has checked price and life against the source

    @property
    def cost_per_minute(self) -> float:
        return self.price_inr / self.life_min


def _row_to_tool(row: Mapping[str, str], where: str) -> ToolSpec:
    def num(name: str, positive: bool = True) -> float:
        try:
            v = float(row[name])
        except (KeyError, TypeError, ValueError) as exc:
            raise CatalogError(f"{where}: {name} must be a number, got {row.get(name)!r}") from exc
        if positive and v <= 0:
            raise CatalogError(f"{where}: {name} must be positive, got {v}")
        return v

    kind = (row.get("kind") or "").strip().lower()
    if kind not in KINDS:
        raise CatalogError(f"{where}: kind must be one of {', '.join(KINDS)}, got {kind!r}")
    groups = tuple(g.strip().upper() for g in (row.get("iso_groups") or "").replace(",", ";").split(";") if g.strip())
    if not groups or any(g not in ("N", "P", "M", "S", "K", "H") for g in groups):
        raise CatalogError(f"{where}: iso_groups must list letters from N,P,M,S,K,H separated by ';'")
    status = (row.get("status") or "unverified").strip().lower()
    if status not in ("verified", "unverified"):
        raise CatalogError(f"{where}: status must be 'verified' or 'unverified'")
    source = (row.get("source") or "").strip()
    if not source:
        raise CatalogError(f"{where}: source is required (catalogue, page or quote date)")
    flutes_raw = (row.get("flutes") or "").strip()
    return ToolSpec(
        tool_id=(row.get("tool_id") or "").strip() or where,
        supplier=(row.get("supplier") or "").strip(),
        series=(row.get("series") or "").strip(),
        kind=kind,
        diameter_mm=num("diameter_mm"),
        thread=(row.get("thread") or "").strip().upper(),
        flutes=int(float(flutes_raw)) if flutes_raw else None,
        coating=(row.get("coating") or "").strip(),
        iso_groups=groups,
        price_inr=num("price_inr"),
        life_min=num("life_min"),
        source=source,
        status=status,
    )


def parse_catalog(rows: Sequence[Mapping[str, str]]) -> List[ToolSpec]:
    return [_row_to_tool(r, f"row {n}") for n, r in enumerate(rows, start=2)]


def load_catalog(path: str) -> List[ToolSpec]:
    """Read a catalogue CSV. A bad file raises; it is never half-loaded."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            missing = [c for c in CATALOG_COLUMNS if c not in (reader.fieldnames or [])]
            if missing:
                raise CatalogError(f"catalogue is missing column(s): {', '.join(missing)}")
            return parse_catalog(list(reader))
    except OSError as exc:
        raise CatalogError(f"cannot read tool catalogue {path!r}: {exc}") from exc


def select_tool(
    catalog: Sequence[ToolSpec], kind: str, diameter_mm: float, material_key: str, thread: str = ""
) -> Optional[ToolSpec]:
    """Cheapest-per-minute tool of the right kind and size for the material group, or None.

    Drills, reamers and taps must match the size (taps: the thread). End mills may
    also be any listed diameter within 0.5 mm, since cutter choice is approximate.
    """
    group = ISO_GROUP.get(material_key, "P")
    tol = 0.5 if kind == "end mill" else DIAMETER_MATCH_MM
    fits = []
    for t in catalog:
        if t.kind != kind or group not in t.iso_groups:
            continue
        if kind == "tap":
            if not thread or t.thread != thread.upper():
                continue
        elif abs(t.diameter_mm - diameter_mm) > tol:
            continue
        fits.append(t)
    if not fits:
        return None
    return min(fits, key=lambda t: (abs(t.diameter_mm - diameter_mm), t.cost_per_minute))


def cost_tool_list(
    tool_uses: Sequence[Mapping[str, Any]],
    catalog: Sequence[ToolSpec],
    material_key: str,
    fallback_rate_per_hour: float,
) -> Dict[str, Any]:
    """Tooling cost for ONE part from its tool list.

    Each use costs minutes / life x price. A use the catalogue cannot supply is
    charged at ``fallback_rate_per_hour`` (the legacy wear rate) and listed under
    ``unpriced`` so it is visible, never free.
    """
    lines: List[Dict[str, Any]] = []
    unpriced: List[Dict[str, Any]] = []
    priced_cost = 0.0
    fallback_cost = 0.0
    priced_min = 0.0
    total_min = 0.0
    for use in tool_uses:
        minutes = float(use["minutes"])
        total_min += minutes
        tool = select_tool(catalog, use["kind"], float(use["diameter_mm"]), material_key, use.get("thread") or "")
        if tool is None:
            cost = minutes / 60.0 * fallback_rate_per_hour
            fallback_cost += cost
            unpriced.append({"kind": use["kind"], "diameter_mm": use["diameter_mm"],
                             "thread": use.get("thread") or "", "minutes": round(minutes, 3),
                             "charged_inr": round(cost, 2), "basis": "legacy wear rate (no catalogue tool)"})
            continue
        cost = minutes / tool.life_min * tool.price_inr
        priced_cost += cost
        priced_min += minutes
        lines.append({"tool_id": tool.tool_id, "supplier": tool.supplier, "kind": tool.kind,
                      "diameter_mm": tool.diameter_mm, "minutes": round(minutes, 3),
                      "life_min": tool.life_min, "price_inr": tool.price_inr, "cost_inr": round(cost, 2),
                      "status": tool.status, "source": tool.source})
    return {
        "per_part_inr": round(priced_cost + fallback_cost, 4),
        "catalogue_inr": round(priced_cost, 4),
        "fallback_inr": round(fallback_cost, 4),
        "coverage_pct": round(100.0 * priced_min / total_min, 1) if total_min > 0 else 0.0,
        "lines": lines,
        "unpriced": unpriced,
        "all_verified": bool(lines) and all(l["status"] == "verified" for l in lines),
    }


_CACHE: Dict[Tuple[str, float], List[ToolSpec]] = {}


def get_catalog(path: Optional[str]) -> Optional[List[ToolSpec]]:
    """Cached catalogue by modification time; None when no path is configured."""
    import os

    if not path:
        return None
    try:
        stamp = os.path.getmtime(path)
    except OSError as exc:
        raise CatalogError(f"cannot read tool catalogue {path!r}: {exc}") from exc
    hit = _CACHE.get((path, stamp))
    if hit is not None:
        return hit
    tools = load_catalog(path)
    _CACHE.clear()
    _CACHE[(path, stamp)] = tools
    return tools
