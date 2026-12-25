"""Tool-life ledger: how much tool life the quotes consume, per tool and supplier.

Tool cost in a quote is already life-based (minutes / life x price per life, with
regrinds spread over every life). The ledger is the other half: it adds up the
minutes that quotes put on each tool so the shop can see, assuming every quote
converts into an order, how many tools, regrinds and inserts that work will use up
and what the purchases will cost when each tool's life is finished.

Pure standard library. It holds no state beyond what the caller gives it; the
caller decides whether to keep a ledger in memory or in a table.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping


def usage_from_tool_list(tool_list: Mapping[str, Any], quantity: int = 1) -> List[Dict[str, Any]]:
    """Per-tool usage of one quote line set (``cost_tool_list`` output) for ``quantity`` parts.

    A feature-average line is split over its suppliers by share, so the usage
    follows the suppliers the average assumes.
    """
    out: List[Dict[str, Any]] = []
    qty = max(int(quantity), 1)
    for line in tool_list.get("lines", []):
        minutes = float(line["minutes"]) * qty
        if line.get("basis") == "feature_average":
            parts = [(m["tool_id"], m["supplier"], m["share"], m) for m in line["suppliers"]]
        else:
            parts = [(line["tool_id"], line["supplier"], 1.0, line)]
        for tool_id, supplier, share, src in parts:
            life = float(src["life_min"])
            ppl = (float(src["price_per_life_inr"]) if "price_per_life_inr" in src
                   else float(src["cost_per_min"]) * life)
            out.append({
                "tool_id": tool_id, "supplier": supplier, "kind": line["kind"],
                "minutes": minutes * share, "life_min": life, "price_per_life_inr": ppl,
                "regrinds": int(src.get("regrinds", 0)),
                "price_each_inr": float(src.get("price_each_inr", 0.0)),
                "regrind_cost_inr": float(src.get("regrind_cost_inr", 0.0)),
                "edges_per_insert": int(src.get("edges_per_insert", 1)),
            })
    return out


class ToolLedger:
    """Running totals of tool-life consumption, keyed by tool id."""

    def __init__(self) -> None:
        self._rows: Dict[str, Dict[str, Any]] = {}

    def add(self, usage: Iterable[Mapping[str, Any]]) -> None:
        for u in usage:
            row = self._rows.get(u["tool_id"])
            if row is None:
                row = {k: u[k] for k in ("tool_id", "supplier", "kind", "life_min", "price_per_life_inr", "regrinds",
                                         "price_each_inr", "regrind_cost_inr", "edges_per_insert")}
                row["minutes"] = 0.0
                self._rows[u["tool_id"]] = row
            row["minutes"] += float(u["minutes"])

    def forecast(self) -> Dict[str, Any]:
        """What the accumulated minutes will use up, tool by tool, and what it costs.

        ``lives`` is minutes / life (a life is one grind of a solid tool or one edge
        of an insert). Whole lives are rounded up, because a tool or edge is bought
        or reground before it can be used again. ``accrued_inr`` is what the quotes
        have charged so far; ``purchase_inr`` is the cash the replacements will cost,
        so the gap is the part of a tool that has been charged but not yet bought.
        """
        tools = []
        accrued_total = purchase_total = 0.0
        for r in sorted(self._rows.values(), key=lambda r: r["tool_id"]):
            lives = r["minutes"] / r["life_min"]
            whole = max(math.ceil(lives - 1e-9), 0)
            if r["edges_per_insert"] > 1:
                units, regrinds = math.ceil(whole / r["edges_per_insert"]), 0
            else:
                units = math.ceil(whole / (1 + r["regrinds"]))
                regrinds = whole - units
            purchase = units * r["price_each_inr"] + regrinds * r["regrind_cost_inr"]
            accrued = lives * r["price_per_life_inr"]
            accrued_total += accrued
            purchase_total += purchase
            tools.append({"tool_id": r["tool_id"], "supplier": r["supplier"], "kind": r["kind"],
                          "minutes": round(r["minutes"], 2), "lives": round(lives, 3),
                          "tools_to_buy": units, "regrinds_to_do": regrinds,
                          "accrued_inr": round(accrued, 2), "purchase_inr": round(purchase, 2)})
        by_supplier: Dict[str, Dict[str, float]] = {}
        for t in tools:
            s = by_supplier.setdefault(t["supplier"], {"tools_to_buy": 0, "regrinds_to_do": 0,
                                                        "accrued_inr": 0.0, "purchase_inr": 0.0})
            for k in s:
                s[k] += t[k]
        for s in by_supplier.values():
            s["accrued_inr"], s["purchase_inr"] = round(s["accrued_inr"], 2), round(s["purchase_inr"], 2)
        return {"tools": tools, "by_supplier": by_supplier,
                "accrued_inr": round(accrued_total, 2), "purchase_inr": round(purchase_total, 2)}
