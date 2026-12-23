"""Per-feature requirements: tolerances, threads, pockets and surface finish.

Requirements can come from the customer, an estimator, or (later) a machine read
of a drawing. Whatever the source, the same rule applies: **only a requirement a
person has confirmed can change a price.** An unconfirmed one is listed and
ignored. That keeps a drawing-reading mistake from silently moving a quote.

A requirement is a mapping, for example::

    {"type": "hole", "diameter_mm": 8.0, "tolerance_mm": 0.0075, "source": "drawing",
     "confirmed": true, "confidence": 0.93, "evidence": "page 1, note 4: Ø8 H7"}   # +/- value
    {"type": "hole", "diameter_mm": 8.0, "tolerance_tier": "tight", "confirmed": true}  # or a tier
    {"type": "dimension", "area_cm2": 6.0, "tolerance_mm": 0.02, "label": "datum face A", "confirmed": true}
    {"type": "thread", "diameter_mm": 6.8, "thread": "M8", "source": "customer", "confirmed": true}
    {"type": "pocket", "area_cm2": 12, "depth_mm": 15, "min_corner_radius_mm": 3, "confirmed": true}
    {"type": "surface_roughness", "ra_um": 1.6, "confirmed": true}

Pure standard library.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from app.services.cutting import COARSE_PITCH_MM, TOLERANCE_FINISH_FACTOR, Dimension, Hole, PartFeatures, Pocket

SOURCES = ("customer", "estimator", "drawing")
HOLE_MATCH_MM = 0.1


@dataclass(frozen=True)
class RequirementReport:
    features: PartFeatures
    accepted: Tuple[Dict[str, Any], ...] = field(default_factory=tuple)
    ignored: Tuple[Dict[str, Any], ...] = field(default_factory=tuple)


def _num(req: Mapping[str, Any], key: str, lo: float, hi: float) -> float:
    v = req.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo < v <= hi:
        raise ValueError(f"{key} must be a number above {lo:g} and up to {hi:g}, got {v!r}")
    return float(v)


def apply_requirements(features: PartFeatures, requirements: Optional[Sequence[Mapping[str, Any]]]) -> RequirementReport:
    """Return the features with every CONFIRMED, valid requirement applied."""
    if not requirements:
        return RequirementReport(features)
    holes: List[Hole] = list(features.holes)
    pockets: List[Pocket] = list(features.pockets)
    dimensions: List[Dimension] = list(features.dimensions)
    scope = features.tolerance_scope
    ra = features.surface_roughness_ra_um
    accepted: List[Dict[str, Any]] = []
    ignored: List[Dict[str, Any]] = []

    def reject(req: Mapping[str, Any], why: str) -> None:
        ignored.append({"requirement": dict(req), "reason": why})

    for req in requirements:
        if req.get("confirmed") is not True:
            reject(req, "not confirmed by a person; unconfirmed requirements never change a price")
            continue
        if req.get("source", "estimator") not in SOURCES:
            reject(req, f"source must be one of {', '.join(SOURCES)}")
            continue
        kind = req.get("type")
        try:
            if kind in ("hole", "thread"):
                d = _num(req, "diameter_mm", 0.0, 200.0)
                idx = [i for i, h in enumerate(holes) if abs(h.diameter_mm - d) <= HOLE_MATCH_MM]
                if not idx:
                    reject(req, f"no hole of diameter {d:g} mm on this part")
                    continue
                if kind == "hole":
                    if req.get("tolerance_mm") is not None:
                        pm = _num(req, "tolerance_mm", 0.0, 1.0)
                        for i in idx:
                            holes[i] = replace(holes[i], tolerance_mm=pm)
                    else:
                        tier = req.get("tolerance_tier")
                        if tier not in TOLERANCE_FINISH_FACTOR:
                            raise ValueError("give tolerance_mm (+/-) or a tolerance_tier of "
                                             + ", ".join(TOLERANCE_FINISH_FACTOR))
                        for i in idx:
                            holes[i] = replace(holes[i], tolerance_tier=tier)
                    scope = "feature"
                else:
                    thread = str(req.get("thread", "")).upper()
                    if thread not in COARSE_PITCH_MM:
                        raise ValueError(f"thread must be one of {', '.join(COARSE_PITCH_MM)}")
                    for i in idx:
                        holes[i] = replace(holes[i], thread=thread)
            elif kind == "pocket":
                radius = req.get("min_corner_radius_mm")
                pockets.append(Pocket(
                    area_cm2=_num(req, "area_cm2", 0.0, 1e5), depth_mm=_num(req, "depth_mm", 0.0, 500.0),
                    min_corner_radius_mm=None if radius is None else _num(req, "min_corner_radius_mm", 0.0, 100.0),
                    perimeter_mm=None if req.get("perimeter_mm") is None else _num(req, "perimeter_mm", 0.0, 1e5)))
            elif kind == "dimension":
                dimensions.append(Dimension(_num(req, "area_cm2", 0.0, 1e5), _num(req, "tolerance_mm", 0.0, 1.0),
                                            str(req.get("label", ""))[:80]))
                scope = "feature"
            elif kind == "surface_roughness":
                ra = _num(req, "ra_um", 0.0, 100.0)
            else:
                raise ValueError(f"unknown requirement type {kind!r}")
        except ValueError as exc:
            reject(req, str(exc))
            continue
        accepted.append(dict(req))

    return RequirementReport(
        replace(features, holes=tuple(holes), pockets=tuple(pockets), surface_roughness_ra_um=ra,
                dimensions=tuple(dimensions), tolerance_scope=scope),
        tuple(accepted), tuple(ignored),
    )
