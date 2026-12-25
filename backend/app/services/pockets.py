"""Pocket recognition from a boundary-representation face graph.

The CAD-kernel side (``brep.py``, needs OCP) turns a STEP solid into plain data: one
``FaceNode`` per face and one adjacency pair per shared edge. This module finds the
pockets in that data. It is pure standard library so the recognition rules can be
tested without a CAD kernel.

What counts as a closed pocket
------------------------------
A planar face F with outward normal n (pointing out of the material, toward the tool) is
a pocket floor when EVERY face that shares an edge with it:

  * lies entirely on the open side of F's plane and rises above it, so F is enclosed on all
    sides. A shoulder, step or slot open at one end fails because one neighbour reaches below
    F's plane or only touches it; a pocket WALL seen as a candidate floor fails because the
    face above it (the block's top) extends back into the material;
  * is a wall (a plane perpendicular to n), a corner radius (a cylinder with its axis
    parallel to n) or a floor fillet (any other surface that rises above F).

The bottom of a drilled or counterbored hole is excluded (its only walls are cylinders);
the hole detector already handles those. Pockets shallower than ``MIN_DEPTH_MM`` are ignored.

What it yields
--------------
Per pocket: floor area, depth (tallest wall), the smallest concave corner radius (the
largest cutter that fits is twice that) and the floor perimeter. A pocket with no corner
radius is reported with ``min_corner_radius_mm = None`` and is later timed with the general
cutter (a sharp-cornered pocket cannot be milled; the CAD is idealised or has an undercut).

Limits: an open pocket is NOT reported (its cutter is not constrained by corners, so
the general roughing cutter is right); pockets whose floors are not planar (a ball-end
3D pocket) are not found; undercuts and T-slots are not recognised.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Sequence, Tuple

Vec = Tuple[float, float, float]

MIN_DEPTH_MM = 1.0
MIN_FLOOR_AREA_MM2 = 4.0
RISE_TOL_MM = 0.01       # a neighbour must reach this far above the floor plane to count as rising
PARALLEL_TOL = 0.02      # |cos| tolerance for "parallel" and "perpendicular" tests


@dataclass(frozen=True)
class FaceNode:
    id: int
    kind: str                       # "plane" | "cylinder" | "other"
    area_mm2: float
    normal: Vec = (0.0, 0.0, 0.0)   # plane: OUTWARD unit normal; cylinder: unit axis
    offset: float = 0.0             # plane: normal . point on plane
    radius_mm: float = 0.0          # cylinder
    concave: bool = False           # cylinder: internal (a hole or inside corner, not a boss or outside round)
    bbox_min: Vec = (0.0, 0.0, 0.0)
    bbox_max: Vec = (0.0, 0.0, 0.0)
    perimeter_mm: float = 0.0       # plane: length of the outer wire


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _extent_along(node: FaceNode, n: Vec) -> Tuple[float, float]:
    """Lowest and highest value of (n . p) over the face's bounding box."""
    lo = hi = 0.0
    for axis in range(3):
        a, b = n[axis] * node.bbox_min[axis], n[axis] * node.bbox_max[axis]
        lo += min(a, b)
        hi += max(a, b)
    return lo, hi


def find_pockets(nodes: Sequence[FaceNode], adjacency: Sequence[Tuple[int, int]]) -> List[Dict[str, Any]]:
    """Closed pockets in the face graph; see the module docstring for the rules."""
    by_id = {n.id: n for n in nodes}
    neighbours: Dict[int, set] = {n.id: set() for n in nodes}
    for a, b in adjacency:
        if a in by_id and b in by_id and a != b:
            neighbours[a].add(b)
            neighbours[b].add(a)

    pockets: List[Dict[str, Any]] = []
    for floor in nodes:
        if floor.kind != "plane" or floor.area_mm2 < MIN_FLOOR_AREA_MM2:
            continue
        n = floor.normal
        walls = [by_id[i] for i in neighbours[floor.id]]
        if not walls:
            continue

        top = floor.offset
        plane_walls = 0
        radii: List[float] = []
        enclosed = True
        for w in walls:
            lo, hi = _extent_along(w, n)
            if lo < floor.offset - RISE_TOL_MM:
                enclosed = False          # reaches below the floor plane: the floor runs out here, or this
                break                     # "floor" is really a wall seen from the side (convex edge)
            if hi - floor.offset < RISE_TOL_MM:
                enclosed = False          # only touches the floor plane: nothing rises from this edge
                break
            top = max(top, hi)
            if w.kind == "plane":
                if abs(_dot(w.normal, n)) > PARALLEL_TOL:
                    enclosed = False      # a plane that is not a wall (a ledge or sloped face)
                    break
                plane_walls += 1
            elif w.kind == "cylinder":
                if abs(abs(_dot(w.normal, n)) - 1.0) > PARALLEL_TOL:
                    enclosed = False      # a cylinder whose axis is not along the pocket
                    break
                if w.concave and w.radius_mm > 0:
                    radii.append(w.radius_mm)
            # "other" faces that rise (a floor fillet) are accepted as is
        if not enclosed or plane_walls == 0:
            continue                      # open, or only cylinders: a hole bottom, not a pocket

        depth = top - floor.offset
        if depth < MIN_DEPTH_MM:
            continue
        pockets.append({
            "area_cm2": round(floor.area_mm2 / 100.0, 4),
            "depth_mm": round(depth, 3),
            "min_corner_radius_mm": round(min(radii), 3) if radii else None,
            "perimeter_mm": round(floor.perimeter_mm, 2) if floor.perimeter_mm > 0 else None,
            "floor_face_id": floor.id,
            "normal": [round(c, 4) for c in n],
        })
    # Largest first; a stable order helps tests and display.
    pockets.sort(key=lambda p: (-p["area_cm2"], p["floor_face_id"]))
    return pockets


def summarise(pockets: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "count": len(pockets),
        "total_floor_area_cm2": round(sum(p["area_cm2"] for p in pockets), 4),
        "deepest_mm": max((p["depth_mm"] for p in pockets), default=0.0),
        "smallest_corner_radius_mm": min(
            (p["min_corner_radius_mm"] for p in pockets if p["min_corner_radius_mm"]), default=None),
        "missing_corner_radius": sum(1 for p in pockets if not p["min_corner_radius_mm"]),
    }


def _unit(v: Sequence[float]) -> Vec:
    m = math.sqrt(sum(c * c for c in v)) or 1.0
    return (v[0] / m, v[1] / m, v[2] / m)
