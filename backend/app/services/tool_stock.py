"""Remaining life of the tools a shop holds.

A shop says how many units of a tool it has. Life used is the cutting minutes of its
quotes (the ``tool_usage`` ledger) since the stock was last counted. This module is the
arithmetic only; ``tool_stock_store`` reads and writes the database.

Pricing is not changed by stock. Each quote is still charged its share of the tool's
life (minutes used / life x price); stock shows how much life is left and when to reorder.
"""
from __future__ import annotations

import math
from typing import Any, Dict

LOW_FRACTION = 0.2  # flag a tool as low when this share of its total life is left


def stock_status(units_on_hand: int, life_min: float, regrinds: int, used_min: float) -> Dict[str, Any]:
    """Life left for ``units_on_hand`` units of one tool after ``used_min`` cutting minutes."""
    units = max(int(units_on_hand), 0)
    life = max(float(life_min), 0.0)
    grinds = 1 + max(int(regrinds), 0)
    used = max(float(used_min), 0.0)
    per_unit_total = life * grinds
    total = units * per_unit_total
    remaining = max(total - used, 0.0)

    # Where the tool in the machine is now: which grind, and minutes left on it.
    if life > 0:
        grind_index = min(int(used // life), units * grinds) if units else 0
        into_grind = used - grind_index * life
        pending_this_grind = max(life - into_grind, 0.0) if remaining > 0 else 0.0
        regrinds_done = min(grind_index, units * (grinds - 1)) if grinds > 1 else 0
    else:
        pending_this_grind, regrinds_done = 0.0, 0

    # Whole units the usage so far has consumed (a unit is spent after all its grinds).
    units_consumed = used / per_unit_total if per_unit_total > 0 else 0.0
    units_to_buy = max(math.ceil(units_consumed) - units, 0)

    if units == 0 or remaining <= 0:
        state = "out" if used > 0 or units == 0 else "ok"
    elif total > 0 and remaining / total <= LOW_FRACTION:
        state = "low"
    else:
        state = "ok"

    return {
        "units_on_hand": units,
        "used_min": round(used, 1),
        "total_life_min": round(total, 1),
        "remaining_min": round(remaining, 1),
        "pending_this_grind_min": round(pending_this_grind, 1),
        "regrinds_done": regrinds_done,
        "units_to_buy": units_to_buy,
        "state": state,
    }


def job_effect(remaining_min: float, job_min: float) -> Dict[str, Any]:
    """What a job of ``job_min`` minutes does to the life a shop has left on a tool."""
    rem = max(float(remaining_min), 0.0)
    job = max(float(job_min), 0.0)
    return {
        "covered_by_stock_min": round(min(rem, job), 1),
        "shortfall_min": round(max(job - rem, 0.0), 1),
        "remaining_after_min": round(max(rem - job, 0.0), 1),
    }
