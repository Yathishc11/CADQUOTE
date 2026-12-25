"""Scrap and rework allowance for a machining quote.

A quote that ignores scrap loses money on every part that has to be remade, and
the loss is larger on the parts most likely to fail: tight tolerances, thin
walls, deep holes, hard materials. This module turns those risks into a scrap
probability and then into an extra cost, using the standard yield argument:

    to deliver n good parts you must make n / (1 - p)
    extra pieces       = n * p / (1 - p)
    cost per good part = variable cost per part * extra pieces / n

``variable cost`` is material + machining + tooling for one part. Set-up and
programming are paid once however many pieces are made, so they are excluded.

IMPORTANT: every coefficient in ``SCRAP_COEFFICIENTS`` is engineering judgement,
not measured on this shop. They give the allowance the right SHAPE (more risk,
more scrap) at a plausible size. Replace them with your own logged scrap using
``blend_with_history`` below, which shrinks the model toward what your shop
actually scrapped, in proportion to how many parts you have logged.

The yield arithmetic matches CNC Cookbook's G-Wizard Estimator, which takes a single scrap
allowance (5 % by default) and divides good parts per hour by it. That site publishes no scrap
rate by job type, so the drivers here (tolerance, material, machine time, stock removed, complexity,
quantity) are engineering judgement, not CNC Cookbook data.

The warp-prone surcharge in the pricing engine already carries its own 12 %
remake allowance; ``warp_prone=True`` here skips that risk to avoid charging it twice.
Pure standard library.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, Mapping, Optional

SCRAP_COEFFICIENTS: Dict[str, Any] = {
    "base": 0.010,
    "tolerance": {"general": 0.000, "precision": 0.010, "tight": 0.030},   # whole-part tier
    # Per toleranced feature when tolerances are given per feature (reamed hole / bored hole / tight face).
    "per_precision_feature": 0.004, "per_tight_feature": 0.010, "feature_tolerance_cap": 0.030,
    "material": {"aluminum": 0.000, "brass": 0.000, "plastic": 0.010, "steel": 0.003,
                 "stainless": 0.008, "titanium": 0.020},
    "thin_wall_mm": 1.5,          # walls thinner than this risk distortion or breakthrough
    "thin_wall": 0.020,
    "deep_hole_ratio": 8.0,       # depth / diameter above this risks drill wander or breakage
    "deep_hole": 0.010,
    "threads_in_hard": 0.004,     # per tapped hole in stainless / titanium (tap breakage), capped below
    "threads_in_hard_cap": 0.020,
    "per_extra_setup": 0.004,     # each setup beyond the first adds a chance of a datum error
    # Exposure: every machine-hour is a chance of tool wear, chatter or a crash. Probability of at
    # least one such event in t hours is 1 - exp(-rate * t); a long, heavily roughed part has more hours.
    "hazard_per_hour": 0.004,
    # Stress release: removing most of the stock lets locked-in stress move the part.
    # Applies above this removed fraction, rising to the value at 100 % removed.
    "stress_removal_start": 0.5, "stress_removal": 0.010,
    # Complexity (0 simple .. 1 very complex, from surface area^1.5 / volume): thin, ribbed or
    # deeply featured shapes are harder to hold and to inspect.
    "complexity": 0.015,
    # Learning effect: early pieces of a run scrap more while the program and fixture are proven.
    # Per-piece probability is scaled by 1 + boost / sqrt(quantity): x2 at 1 piece, x1.3 at 10, x1.1 at 100.
    "first_run_boost": 1.0,
    "max": 0.300,
    "history_weight": 20.0,       # pseudo-parts of prior belief when blending with logged scrap
}

# CNC Cookbook's G-Wizard Estimator defaults its scrap allowance to 5 % of production. Reported beside
# the model's figure for comparison only; the site publishes no breakdown by job type.
CNC_COOKBOOK_DEFAULT_ALLOWANCE = 0.05


def scrap_probability(
    material_key: str,
    tolerance_tier: str,
    number_of_setups: int = 1,
    min_wall_mm: Optional[float] = None,
    deepest_hole_ratio: Optional[float] = None,
    tapped_holes: int = 0,
    warp_prone: bool = False,
    coefficients: Optional[Mapping[str, Any]] = None,
    *,
    quantity: int = 1,
    complexity_norm: float = 0.0,
    removal_fraction: Optional[float] = None,
    cycle_hours: float = 0.0,
    tolerance_classes: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    """Probability a piece is scrapped, with each contributing term listed.

    Independent risks combine as 1 - prod(1 - p_i). The result is then scaled for the learning
    effect of a short run. ``tolerance_classes`` (counts of "precision" and "tight" features)
    replaces the whole-part tier when tolerances are given per feature.
    """
    c = coefficients or SCRAP_COEFFICIENTS
    terms: Dict[str, float] = {"base": c["base"]}
    if tolerance_classes is not None:
        terms["tolerance"] = min(
            c["per_precision_feature"] * int(tolerance_classes.get("precision", 0))
            + c["per_tight_feature"] * int(tolerance_classes.get("tight", 0)),
            c["feature_tolerance_cap"])
    else:
        terms["tolerance"] = c["tolerance"].get(tolerance_tier, 0.0)
    terms["material"] = c["material"].get(material_key, 0.005)
    if not warp_prone and min_wall_mm is not None and 0 < min_wall_mm < c["thin_wall_mm"]:
        terms["thin_wall"] = c["thin_wall"]
    if deepest_hole_ratio is not None and deepest_hole_ratio > c["deep_hole_ratio"]:
        terms["deep_hole"] = c["deep_hole"]
    if material_key in ("stainless", "titanium") and tapped_holes > 0:
        terms["threads_in_hard"] = min(c["threads_in_hard"] * tapped_holes, c["threads_in_hard_cap"])
    if number_of_setups > 1:
        terms["setups"] = c["per_extra_setup"] * (number_of_setups - 1)
    if cycle_hours > 0:
        terms["machine_time"] = 1.0 - math.exp(-c["hazard_per_hour"] * cycle_hours)
    if removal_fraction is not None and not warp_prone and removal_fraction > c["stress_removal_start"]:
        span = max(1.0 - c["stress_removal_start"], 1e-9)
        terms["stress_release"] = c["stress_removal"] * min((removal_fraction - c["stress_removal_start"]) / span, 1.0)
    if complexity_norm > 0:
        terms["complexity"] = c["complexity"] * min(max(complexity_norm, 0.0), 1.0)

    survive = 1.0
    for v in terms.values():
        survive *= 1.0 - min(max(v, 0.0), 0.999)
    steady = 1.0 - survive
    boost = 1.0 + c["first_run_boost"] / math.sqrt(max(int(quantity), 1))
    p = min(steady * boost, c["max"])
    return {"probability": round(p, 5), "steady_state_probability": round(steady, 5),
            "first_run_factor": round(boost, 3),
            "terms": {k: round(v, 5) for k, v in terms.items() if v},
            "capped": steady * boost > c["max"],
            "reference_cnc_cookbook_default": CNC_COOKBOOK_DEFAULT_ALLOWANCE}


def scrap_allowance(
    quantity: int,
    probability: float,
    variable_cost_per_part: float,
    coefficients: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Extra cost per good part to cover expected scrap and proving pieces."""
    # No separate "proving piece": for a one-off the first piece IS the part, and the
    # chance it must be remade is already p / (1 - p) extra pieces.
    c = coefficients or SCRAP_COEFFICIENTS
    n = max(int(quantity), 1)
    p = min(max(probability, 0.0), c["max"])
    extra_pieces = n * p / (1.0 - p)
    return {
        "expected_scrap_pieces": round(extra_pieces, 3),
        "extra_pieces": round(extra_pieces, 3),
        "pieces_to_make": round(n + extra_pieces, 3),
        "cost_per_good_part": round(variable_cost_per_part * extra_pieces / n, 4),
        "uplift_pct": round(100.0 * extra_pieces / n, 2),
    }


def blend_with_history(
    prior_probability: float, pieces_made: int, pieces_scrapped: int,
    coefficients: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Shrink the model's probability toward the shop's logged scrap rate.

        p = (scrapped + w * prior) / (made + w),   w = history_weight pseudo-parts

    With little history the model dominates; with a lot, the shop's own record does.
    """
    if pieces_made < 0 or pieces_scrapped < 0 or pieces_scrapped > pieces_made:
        raise ValueError("pieces_scrapped must be between 0 and pieces_made")
    w = float((coefficients or SCRAP_COEFFICIENTS)["history_weight"])
    p = (pieces_scrapped + w * prior_probability) / (pieces_made + w)
    observed = pieces_scrapped / pieces_made if pieces_made else None
    return {"probability": round(p, 5), "observed": None if observed is None else round(observed, 5),
            "pieces_made": pieces_made, "history_weight": w}


def summarise_history(records: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, float]]:
    """Total pieces made and scrapped per (material, tolerance) from job records.

    Each record needs ``material``, ``tolerance_tier``, ``pieces_made`` and
    ``pieces_scrapped``. Returns {"steel/tight": {"made": .., "scrapped": ..}, ...}.
    """
    out: Dict[str, Dict[str, float]] = {}
    for r in records:
        key = f"{r['material']}/{r['tolerance_tier']}"
        made, bad = int(r["pieces_made"]), int(r["pieces_scrapped"])
        if made < 0 or bad < 0 or bad > made or not math.isfinite(made + bad):
            raise ValueError(f"bad scrap record for {key}: made={made}, scrapped={bad}")
        slot = out.setdefault(key, {"made": 0, "scrapped": 0})
        slot["made"] += made
        slot["scrapped"] += bad
    return out
