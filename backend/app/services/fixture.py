"""Hours to make the non-standard fixture a part needs, from the part itself.

Every coefficient below is a judgement, not a measurement. They are not fitted to real
fixture build logs, and the result is reported with its breakdown so a shop can see
(and correct) what drove it. Only the inputs are measured.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

BASE_H = 0.75               # soft jaws or a clamp plate for a simple part
PER_EXTRA_SETUP_H = 0.5     # each setup after the first needs its own workholding
MAX_EXTRA_SETUPS = 6
SIZE_FREE_CM = 15.0         # parts up to this long fit standard jaws and clamps
SIZE_H_PER_10CM = 0.25      # longer parts need a larger plate and more clamps
SIZE_MAX_H = 1.5
THIN_WALL_MM = 2.0
THIN_WALL_H = 0.75          # support blocks / strap clamps so the wall does not deflect
WARP_H = 0.75               # clamping that does not add stress to a warp-prone part
TIGHT_TOLERANCE_H = 0.5     # located on dowels so setups repeat
FIVE_AXIS_H = 0.5           # tool clearance around the workholding
MIN_H, MAX_H = 0.5, 8.0


def _batch_factor(quantity: int) -> Tuple[float, str]:
    if quantity <= 1:
        return 0.6, "one-off: quick workholding"
    if quantity < 10:
        return 0.85, "small batch"
    return 1.0, "batch of 10 or more"


def fixture_hours(
    *,
    setups: int,
    longest_cm: float,
    min_wall_mm: Optional[float],
    warp_prone: bool,
    tolerance_tier: str,
    machine_type: str,
    quantity: int,
) -> Dict[str, Any]:
    """Hours for one fixture and the terms that make it up."""
    terms: List[Dict[str, Any]] = [{"term": "base workholding", "hours": BASE_H}]

    extra = max(0, min(int(setups) - 1, MAX_EXTRA_SETUPS))
    if extra:
        terms.append({"term": f"{extra} extra setup{'s' if extra > 1 else ''}", "hours": extra * PER_EXTRA_SETUP_H})

    over = max(float(longest_cm) - SIZE_FREE_CM, 0.0)
    if over > 0:
        terms.append({"term": f"long part ({longest_cm:.0f} cm)", "hours": min(over / 10.0 * SIZE_H_PER_10CM, SIZE_MAX_H)})

    if min_wall_mm is not None and 0 < float(min_wall_mm) < THIN_WALL_MM:
        terms.append({"term": f"thin wall ({float(min_wall_mm):.1f} mm)", "hours": THIN_WALL_H})
    if warp_prone:
        terms.append({"term": "warp risk", "hours": WARP_H})
    if (tolerance_tier or "general").lower() != "general":
        terms.append({"term": f"{tolerance_tier} tolerance", "hours": TIGHT_TOLERANCE_H})
    if machine_type == "5-axis":
        terms.append({"term": "5-axis clearance", "hours": FIVE_AXIS_H})

    subtotal = sum(t["hours"] for t in terms)
    factor, why = _batch_factor(int(quantity))
    hours = min(max(subtotal * factor, MIN_H), MAX_H)
    return {"hours": round(hours, 2), "subtotal_hours": round(subtotal, 2), "batch_factor": factor,
            "batch_note": why, "terms": terms}
