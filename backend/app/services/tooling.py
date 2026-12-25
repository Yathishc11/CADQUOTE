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
KINDS = ("end mill", "drill", "spot drill", "tap", "reamer", "boring bar", "insert")
# Optional columns (blank means 1, or 0 for regrinds):
#   pack_qty         pieces in the pack the price is quoted for (price_inr is the PACK price)
#   edges_per_insert usable cutting edges on one insert (kind "insert" only; required there)
#   regrinds         times a worn solid tool is reground (0 = thrown away)
#   regrind_cost_inr price of one regrind
# For kind "insert", life_min is the minutes one EDGE lasts and diameter_mm is the
# diameter of the milling cutter the insert is mounted in (an insert row competes
# with solid end mills for that cutter size). For solid tools life_min is the life
# of one grind, and every regrind is assumed to restore the same life.
#   dia_min_mm/dia_max_mm  a series-level row (a price for "any size from a to b"), used by the
#                    feature-average mode; diameter_mm is then a representative size
#   thread "ANY"     a tap row that stands for any thread (series-level price)
OPTIONAL_COLUMNS = ("pack_qty", "edges_per_insert", "regrinds", "regrind_cost_inr", "dia_min_mm", "dia_max_mm")
COST_MODES = ("average", "direct")
AVERAGE_BAND_FRACTION = 0.20   # feature average: tools within +-20 % of the diameter (at least +-1 mm)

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
    pack_qty: int = 1
    edges_per_insert: int = 1
    regrinds: int = 0
    regrind_cost_inr: float = 0.0
    dia_min_mm: Optional[float] = None
    dia_max_mm: Optional[float] = None

    @property
    def price_per_life_inr(self) -> float:
        """Money spent per ``life_min`` of cutting.

        Solid tool: (price of one tool + regrinds x regrind price) / (1 + regrinds).
        Insert: price of one insert / usable edges.
        """
        each = self.price_inr / self.pack_qty
        return (each + self.regrinds * self.regrind_cost_inr) / (1 + self.regrinds) / self.edges_per_insert

    @property
    def cost_per_minute(self) -> float:
        return self.price_per_life_inr / self.life_min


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

    def count(name: str) -> int:
        raw = (row.get(name) or "").strip()
        if not raw:
            if kind == "insert":
                raise CatalogError(f"{where}: {name} is required for an insert")
            return 1
        try:
            v = float(raw)
        except ValueError as exc:
            raise CatalogError(f"{where}: {name} must be a whole number, got {raw!r}") from exc
        if v < 1 or v != int(v):
            raise CatalogError(f"{where}: {name} must be a whole number of at least 1, got {raw!r}")
        return int(v)

    pack_qty = count("pack_qty")
    edges = count("edges_per_insert")
    regrinds_raw = (row.get("regrinds") or "").strip()
    regrind_cost_raw = (row.get("regrind_cost_inr") or "").strip()
    try:
        regrinds = int(float(regrinds_raw)) if regrinds_raw else 0
        regrind_cost = float(regrind_cost_raw) if regrind_cost_raw else 0.0
    except ValueError as exc:
        raise CatalogError(f"{where}: regrinds/regrind_cost_inr must be numbers") from exc
    if regrinds < 0 or regrind_cost < 0 or (regrinds > 0 and regrind_cost <= 0):
        raise CatalogError(f"{where}: regrinds needs a positive regrind_cost_inr (and neither may be negative)")
    if kind == "insert" and regrinds:
        raise CatalogError(f"{where}: inserts are not reground")
    def opt_dia(name: str) -> Optional[float]:
        raw = (row.get(name) or "").strip()
        if not raw:
            return None
        try:
            v = float(raw)
        except ValueError as exc:
            raise CatalogError(f"{where}: {name} must be a number, got {raw!r}") from exc
        if v <= 0:
            raise CatalogError(f"{where}: {name} must be positive, got {v}")
        return v

    dia_min, dia_max = opt_dia("dia_min_mm"), opt_dia("dia_max_mm")
    if (dia_min is None) != (dia_max is None) or (dia_min is not None and dia_min > dia_max):
        raise CatalogError(f"{where}: dia_min_mm and dia_max_mm must both be given, min <= max")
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
        pack_qty=pack_qty,
        edges_per_insert=edges,
        regrinds=regrinds,
        regrind_cost_inr=regrind_cost,
        dia_min_mm=dia_min,
        dia_max_mm=dia_max,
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
    # An end-mill use may also be served by an indexable cutter of that diameter.
    kinds = (kind, "insert") if kind == "end mill" else (kind,)
    for t in catalog:
        if t.kind not in kinds or group not in t.iso_groups:
            continue
        if kind == "tap":
            if not thread or t.thread != thread.upper():
                continue
        elif kind != "spot drill" and abs(t.diameter_mm - diameter_mm) > tol:
            continue
        fits.append(t)
    if not fits:
        return None
    return min(fits, key=lambda t: (abs(t.diameter_mm - diameter_mm), t.cost_per_minute))


def _band_candidates(
    catalog: Sequence[ToolSpec], kind: str, diameter_mm: float, material_key: str, thread: str
) -> List[ToolSpec]:
    group = ISO_GROUP.get(material_key, "P")
    kinds = (kind, "insert") if kind == "end mill" else (kind,)
    band = max(1.0, AVERAGE_BAND_FRACTION * diameter_mm)
    out = []
    for t in catalog:
        if t.kind not in kinds or group not in t.iso_groups:
            continue
        if kind == "tap" and (not thread or t.thread not in (thread.upper(), "ANY")):
            continue
        if kind == "spot drill":
            pass  # the cycle model gives a spot drill no size; any spot drill for the material serves
        elif t.dia_min_mm is not None:
            if not (t.dia_min_mm - 1e-9 <= diameter_mm <= t.dia_max_mm + 1e-9):
                continue
        elif kind != "tap" and abs(t.diameter_mm - diameter_mm) > band:
            continue
        out.append(t)
    return out


def average_tool_cost(
    catalog: Sequence[ToolSpec], kind: str, diameter_mm: float, material_key: str, thread: str = ""
) -> Optional[Dict[str, Any]]:
    """Typical cost per cutting minute for a FEATURE, not for one named tool.

    Every catalogue tool that could do the job (right kind, ISO group, size within
    +-20 %, or the series range it covers) is costed per minute, price per life
    including regrinds. Each supplier then counts once, by the median of its tools,
    and the suppliers are averaged. One premium tool or one cheap one therefore
    cannot set the price, and a supplier with many catalogue rows cannot dominate.
    ``None`` when nothing in the catalogue fits.
    """
    fits = _band_candidates(catalog, kind, diameter_mm, material_key, thread)
    if not fits:
        return None
    by_supplier: Dict[str, List[ToolSpec]] = {}
    for t in fits:
        by_supplier.setdefault(t.supplier or "unknown", []).append(t)
    mix = []
    for supplier, tools in sorted(by_supplier.items()):
        tools = sorted(tools, key=lambda t: t.cost_per_minute)
        n = len(tools)
        med = tools[n // 2].cost_per_minute if n % 2 else (tools[n // 2 - 1].cost_per_minute + tools[n // 2].cost_per_minute) / 2
        rep = min(tools, key=lambda t: abs(t.cost_per_minute - med))
        mix.append({"supplier": supplier, "tool_id": rep.tool_id, "tools_considered": n,
                    "cost_per_min": med, "life_min": rep.life_min, "regrinds": rep.regrinds,
                    "price_each_inr": rep.price_inr / rep.pack_qty, "regrind_cost_inr": rep.regrind_cost_inr,
                    "edges_per_insert": rep.edges_per_insert})
    share = 1.0 / len(mix)
    for m in mix:
        m["share"] = share
    cpm = sum(m["cost_per_min"] for m in mix) * share
    return {
        "cost_per_min": cpm,
        "life_min": sum(m["life_min"] for m in mix) * share,
        "suppliers": mix,
        "tools_considered": len(fits),
        "min_cost_per_min": min(t.cost_per_minute for t in fits),
        "max_cost_per_min": max(t.cost_per_minute for t in fits),
        "all_verified": all(t.status == "verified" for t in fits),
    }


def selection_key(kind: str, diameter_mm: float, thread: str = "") -> str:
    """Stable key for one tool use, shared by the pricing lines and the shop's picks."""
    return f"{kind}:{diameter_mm:g}" + (f":{thread.upper()}" if thread else "")


def _find_selected(catalog: Sequence[ToolSpec], tool_id: Optional[str], material_key: str) -> Optional[ToolSpec]:
    """The catalogue row a shop picked; prefers the row for this material's ISO group."""
    if not tool_id:
        return None
    group = ISO_GROUP.get(material_key, "P")
    rows = [t for t in catalog if t.tool_id == tool_id]
    for t in rows:
        if group in t.iso_groups:
            return t
    return rows[0] if rows else None


def cost_tool_list(
    tool_uses: Sequence[Mapping[str, Any]],
    catalog: Sequence[ToolSpec],
    material_key: str,
    fallback_rate_per_hour: float,
    mode: str = "direct",
    selections: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Tooling cost for ONE part from its tool list.

    ``mode="direct"`` prices each use with the single cheapest matching tool;
    ``mode="average"`` prices it at the feature average (see ``average_tool_cost``).

    Each use costs minutes / life x price. A use the catalogue cannot supply is
    charged at ``fallback_rate_per_hour`` (the legacy wear rate) and listed under
    ``unpriced`` so it is visible, never free.

    ``selections`` maps a use key (``selection_key``: kind and diameter, e.g.
    ``"end mill:12"``) to the ``tool_id`` a shop chose. A chosen tool is priced
    directly from its own price, life and regrinds in place of the average.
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
        if mode not in COST_MODES:
            raise ValueError(f"mode must be one of {COST_MODES}, got {mode!r}")
        avg = None
        tool = None
        key = selection_key(use["kind"], float(use["diameter_mm"]), use.get("thread") or "")
        chosen = _find_selected(catalog, (selections or {}).get(key), material_key)
        if chosen is not None:
            tool = chosen
        elif mode == "average":
            avg = average_tool_cost(catalog, use["kind"], float(use["diameter_mm"]), material_key, use.get("thread") or "")
        else:
            tool = select_tool(catalog, use["kind"], float(use["diameter_mm"]), material_key, use.get("thread") or "")
        if avg is not None:
            cost = minutes * avg["cost_per_min"]
            priced_cost += cost
            priced_min += minutes
            lines.append({"tool_id": "AVG:%s:%g" % (use["kind"], float(use["diameter_mm"])),
                          "supplier": "+".join(m["supplier"] for m in avg["suppliers"]), "kind": use["kind"],
                          "diameter_mm": float(use["diameter_mm"]), "minutes": round(minutes, 3),
                          "life_min": round(avg["life_min"], 2), "price_inr": None,
                          "price_per_life_inr": round(avg["cost_per_min"] * avg["life_min"], 4),
                          "cost_inr": round(cost, 2), "basis": "feature_average", "selection_key": key,
                          "status": "verified" if avg["all_verified"] else "unverified",
                          "source": f"average of {avg['tools_considered']} catalogue tools from {len(avg['suppliers'])} supplier(s)",
                          "cost_per_min": round(avg["cost_per_min"], 5),
                          "range_per_min": [round(avg["min_cost_per_min"], 5), round(avg["max_cost_per_min"], 5)],
                          "suppliers": [{**m, "cost_per_min": round(m["cost_per_min"], 5)} for m in avg["suppliers"]]})
            continue
        if tool is None:
            cost = minutes / 60.0 * fallback_rate_per_hour
            fallback_cost += cost
            unpriced.append({"kind": use["kind"], "diameter_mm": use["diameter_mm"],
                             "thread": use.get("thread") or "", "minutes": round(minutes, 3),
                             "charged_inr": round(cost, 2), "basis": "legacy wear rate (no catalogue tool)",
                             "selection_key": key})
            continue
        cost = minutes / tool.life_min * tool.price_per_life_inr
        priced_cost += cost
        priced_min += minutes
        lines.append({"tool_id": tool.tool_id, "supplier": tool.supplier, "kind": tool.kind,
                      "diameter_mm": tool.diameter_mm, "minutes": round(minutes, 3),
                      "life_min": tool.life_min, "price_inr": tool.price_inr,
                      "price_per_life_inr": round(tool.price_per_life_inr, 4), "cost_inr": round(cost, 2),
                      "status": tool.status, "source": tool.source,
                      "basis": "selected" if chosen is not None else "direct", "selection_key": key,
                      "regrinds": tool.regrinds, "regrind_cost_inr": tool.regrind_cost_inr,
                      "price_each_inr": tool.price_inr / tool.pack_qty, "edges_per_insert": tool.edges_per_insert})
    return {
        "per_part_inr": round(priced_cost + fallback_cost, 4),
        "catalogue_inr": round(priced_cost, 4),
        "fallback_inr": round(fallback_cost, 4),
        "coverage_pct": round(100.0 * priced_min / total_min, 1) if total_min > 0 else 0.0,
        "lines": lines,
        "unpriced": unpriced,
        "mode": mode,
        "all_verified": bool(lines) and all(l["status"] == "verified" for l in lines),
    }


_CACHE: Dict[Tuple[str, float], List[ToolSpec]] = {}

# The shared tool library lives in the database (table tool_catalog). It is held in memory
# because pricing reads it synchronously; tool_catalog_store refreshes it.
DB_SOURCE = "db"
_DB: Dict[str, object] = {"tools": None}


def set_db_catalog(tools: Optional[Sequence[ToolSpec]]) -> None:
    _DB["tools"] = list(tools) if tools else None


def get_catalog(path: Optional[str]) -> Optional[List[ToolSpec]]:
    """Cached catalogue by modification time; None when no path is configured."""
    import os

    if not path:
        return None
    if path == DB_SOURCE:
        return _DB["tools"]  # type: ignore[return-value]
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


def search_tools(
    catalog: Sequence[ToolSpec],
    kind: str,
    diameter_mm: float,
    material_key: str = "",
    thread: str = "",
    supplier: str = "",
) -> Dict[str, object]:
    """Tools a shop could pick for a given size, cheapest per minute first.

    Same size rules as the feature average. ``material_key`` may be blank (any ISO
    group). When nothing fits, ``found`` is False and ``nearest`` names the closest
    sizes we do have for that kind, so a gap is stated and not hidden.
    """
    if kind not in KINDS:
        raise ValueError(f"unknown tool kind {kind!r}; use one of {', '.join(KINDS)}")
    if material_key:
        fits = _band_candidates(catalog, kind, diameter_mm, material_key, thread)
    else:
        seen: Dict[Tuple[str, str, str], ToolSpec] = {}
        for g_key in ("steel", "aluminum", "stainless", "titanium"):
            for t in _band_candidates(catalog, kind, diameter_mm, g_key, thread):
                seen[(t.tool_id, t.supplier, ",".join(t.iso_groups))] = t
        fits = list(seen.values())
    if supplier:
        fits = [t for t in fits if t.supplier.lower() == supplier.lower()]
    fits.sort(key=lambda t: (t.cost_per_minute, t.supplier, t.tool_id))

    def row(t: ToolSpec) -> Dict[str, object]:
        return {
            "tool_id": t.tool_id, "supplier": t.supplier, "series": t.series, "kind": t.kind,
            "diameter_mm": t.diameter_mm, "dia_min_mm": t.dia_min_mm, "dia_max_mm": t.dia_max_mm,
            "coating": t.coating, "iso_groups": list(t.iso_groups), "price_inr": t.price_inr,
            "pack_qty": t.pack_qty, "life_min": t.life_min, "regrinds": t.regrinds,
            "total_life_min": round(t.life_min * (1 + t.regrinds), 1),
            "cost_per_min": round(t.cost_per_minute, 2), "status": t.status,
            "price_is_from_price": "From-price" in t.source or "From-price" in t.series,
        }

    out: Dict[str, object] = {
        "kind": kind, "diameter_mm": diameter_mm, "material": material_key or "any",
        "found": bool(fits), "count": len(fits), "tools": [row(t) for t in fits],
    }
    if not fits:
        same = [t for t in catalog if t.kind == kind or (kind == "end mill" and t.kind == "insert")]
        same.sort(key=lambda t: abs(t.diameter_mm - diameter_mm))
        out["nearest"] = [
            {"tool_id": t.tool_id, "supplier": t.supplier, "diameter_mm": t.diameter_mm}
            for t in same[:5]
        ]
        out["message"] = (
            f"No {kind} data for diameter {diameter_mm:g} mm"
            + (f" in material group {material_key}" if material_key else "")
            + (f" thread {thread}" if thread else "")
            + ". Pricing falls back to the built-in wear rate for this tool."
        )
    return out


def coverage_report(catalog: Sequence[ToolSpec], sizes: Sequence[float] = (3, 4, 5, 6, 8, 10, 12, 16, 20, 25)) -> List[Dict[str, object]]:
    """Every (kind, material, size) the quote engine may ask for that has no catalogue tool."""
    gaps: List[Dict[str, object]] = []
    for kind in ("end mill", "drill", "reamer"):
        for mat in ("steel", "aluminum", "stainless", "titanium"):
            for d in sizes:
                if not _band_candidates(catalog, kind, float(d), mat, ""):
                    gaps.append({"kind": kind, "material": mat, "diameter_mm": float(d)})
    for mat in ("steel", "aluminum", "stainless", "titanium"):
        if not any(t.kind == "spot drill" and ISO_GROUP[mat] in t.iso_groups for t in catalog):
            gaps.append({"kind": "spot drill", "material": mat, "diameter_mm": None})
        if not any(t.kind == "tap" and ISO_GROUP[mat] in t.iso_groups for t in catalog):
            gaps.append({"kind": "tap", "material": mat, "diameter_mm": None})
    return gaps
