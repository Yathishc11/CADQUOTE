"""B-rep feature recognition for STEP files.

Reads the exact boundary representation with OpenCASCADE (via the optional
`cadquery-ocp` package) instead of relying on mesh heuristics:

- Holes: internal cylindrical faces grouped by axis+radius, with fitted
  diameter and depth. Partial internal radii (fillets) are excluded by
  requiring a (near) full circular sweep.
- Machining directions: distinct hole-axis clusters — the number of
  orientations the part must be presented to a 3-axis spindle to drill
  everything. This drives the setup count in pricing.

Everything degrades gracefully: if OCP is not installed or the file cannot
be parsed, callers get ``None`` and the mesh-based pipeline stands alone.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:  # pragma: no cover - import guard exercised implicitly
    from OCP.Bnd import Bnd_Box
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepTools import BRepTools
    from OCP.GProp import GProp_GProps
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
    from OCP.TopExp import TopExp, TopExp_Explorer
    from OCP.TopoDS import TopoDS

    # OCP 8.x renamed the static downcast TopoDS.Face_s -> TopoDS.Face.
    _to_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face

    OCP_AVAILABLE = True
except ImportError:  # pragma: no cover
    OCP_AVAILABLE = False

try:  # pragma: no cover - pocket recognition needs these extra OCP pieces
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_IndexedMapOfShape

    from app.services.pockets import FaceNode, find_pockets

    POCKETS_AVAILABLE = OCP_AVAILABLE
except ImportError:  # pragma: no cover
    POCKETS_AVAILABLE = False

_MAX_POCKET_FACES = 3000  # beyond this the face graph is too slow to build per upload

# A hole must sweep (close to) a full circle; internal corner fillets are
# quarter/half cylinders and must not count as drilled holes.
_FULL_SWEEP_RAD = 5.5  # ~315 deg out of 2*pi
_AXIS_CLUSTER_COS = math.cos(math.radians(10.0))
_MAX_HOLES = 200


@dataclass
class _CylGroup:
    """Cylindrical faces sharing one axis+radius (i.e. one physical hole)."""

    radius: float
    direction: Tuple[float, float, float]
    sweep_rad: float = 0.0
    depth: float = 0.0
    face_count: int = 0


@dataclass
class BRepFeatures:
    """Exact features recovered from the STEP boundary representation."""

    hole_count: int
    hole_diameters_mm: List[float]
    holes: List[Dict[str, Any]]
    machining_direction_count: int
    planar_normal_clusters: int
    face_count: int
    cylindrical_face_count: int
    planar_face_count: int
    # Exact mass properties (mm-based, from the solid model — trustworthy
    # even when the tessellated mesh is open or self-intersecting).
    volume_mm3: float = 0.0
    surface_area_mm2: float = 0.0
    bbox_mm: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    # Distinct solid bodies in the file: >1 means an assembly was uploaded,
    # which cannot be quoted as a single machined part.
    solid_count: int = 1
    # Closed pockets found by app.services.pockets: [{area_cm2, depth_mm, min_corner_radius_mm, ...}].
    pockets: List[Dict[str, Any]] = field(default_factory=list)
    # Total area of planar faces (mm2). The rest of the surface is curved and
    # needs slower, finer 3D finishing; see services/cutting.py.
    planar_area_mm2: float = 0.0

    def as_analysis_fields(self) -> Dict[str, Any]:
        """Keys merged into the geometry-analysis payload."""
        return {
            "hole_count": self.hole_count,
            "hole_diameters_mm": self.hole_diameters_mm or None,
            "machining_direction_count": self.machining_direction_count,
            "brep_hole_data": self.holes or None,
            "solid_count": self.solid_count,
            "planar_area_mm2": self.planar_area_mm2 or None,
            "brep_pocket_data": self.pockets or None,
        }


def _fold_direction(x: float, y: float, z: float) -> Tuple[float, float, float]:
    """Canonicalize an undirected axis so +d and -d compare equal."""
    for component in (x, y, z):
        if abs(component) > 1e-9:
            if component < 0:
                return (-x, -y, -z)
            break
    return (x, y, z)


def _cluster_directions(directions: List[Tuple[float, float, float]]) -> int:
    """Count distinct undirected directions (10 degree tolerance)."""
    clusters: List[Tuple[float, float, float]] = []
    for d in directions:
        if not any(abs(d[0] * c[0] + d[1] * c[1] + d[2] * c[2]) >= _AXIS_CLUSTER_COS for c in clusters):
            clusters.append(d)
    return len(clusters)


def _single_index_axis(directions: List[Tuple[float, float, float]], tol: float = 0.05) -> bool:
    """True if one axis A exists with every direction parallel or perpendicular
    to it, i.e. the part is reachable by rotating about A (4th-axis indexing).
    Candidates are the directions themselves and their pairwise normals."""
    dirs = list({tuple(round(c, 3) for c in d) for d in directions})
    if len(dirs) > 60:  # O(n^3) search; that many directions isn't indexing work
        return False
    candidates = list(dirs)
    for i in range(len(dirs)):
        for j in range(i + 1, len(dirs)):
            (ax, ay, az), (bx, by, bz) = dirs[i], dirs[j]
            cx, cy, cz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
            n = math.sqrt(cx * cx + cy * cy + cz * cz)
            if n > 1e-6:
                candidates.append((cx / n, cy / n, cz / n))
    for a in candidates:
        dots = (abs(d[0] * a[0] + d[1] * a[1] + d[2] * a[2]) for d in dirs)
        if all(dot < tol or dot > 1 - tol for dot in dots):
            return True
    return False


def _read_step_shape(file_path: str):
    reader = STEPControl_Reader()
    if reader.ReadFile(file_path) != IFSelect_RetDone:
        raise ValueError("STEP reader could not parse the file")
    reader.TransferRoots()
    shape = reader.OneShape()
    if shape is None or shape.IsNull():
        raise ValueError("STEP file contains no transferable shape")
    return shape


def _face_area(face) -> float:
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    return float(props.Mass())


def _extract_pockets(shape) -> List[Dict[str, Any]]:
    """Build the face graph from the solid and find its closed pockets.

    NOT YET RUN AGAINST REAL STEP FILES: written against the OCP API without a kernel to test on.
    It must be validated on real parts before its output is allowed to change a price (the
    USE_BREP_POCKETS setting keeps it report-only until then). Any failure returns [] so
    the rest of the analysis is unaffected.
    """
    if not POCKETS_AVAILABLE:
        return []
    try:
        face_map = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_FACE, face_map)
        if face_map.Extent() > _MAX_POCKET_FACES:
            logger.info("Pocket search skipped: %s faces", face_map.Extent())
            return []

        nodes: List[FaceNode] = []
        for index in range(1, face_map.Extent() + 1):
            face = _to_face(face_map.FindKey(index))
            adaptor = BRepAdaptor_Surface(face)
            surface_type = adaptor.GetType()
            box = Bnd_Box()
            BRepBndLib.AddOptimal_s(face, box, True, False)
            lo, hi = box.CornerMin(), box.CornerMax()
            bbox_min = (float(lo.X()), float(lo.Y()), float(lo.Z()))
            bbox_max = (float(hi.X()), float(hi.Y()), float(hi.Z()))
            area = _face_area(face)
            reversed_face = face.Orientation() == TopAbs_REVERSED

            if surface_type == GeomAbs_Plane:
                plane = adaptor.Plane()
                d = plane.Axis().Direction()
                n = (float(d.X()), float(d.Y()), float(d.Z()))
                if reversed_face:
                    n = (-n[0], -n[1], -n[2])
                loc = plane.Location()
                offset = n[0] * float(loc.X()) + n[1] * float(loc.Y()) + n[2] * float(loc.Z())
                wire_props = GProp_GProps()
                BRepGProp.LinearProperties_s(BRepTools.OuterWire_s(face), wire_props)
                nodes.append(FaceNode(index, "plane", area, n, offset, bbox_min=bbox_min, bbox_max=bbox_max,
                                      perimeter_mm=float(wire_props.Mass())))
            elif surface_type == GeomAbs_Cylinder:
                cylinder = adaptor.Cylinder()
                d = cylinder.Axis().Direction()
                nodes.append(FaceNode(index, "cylinder", area, (float(d.X()), float(d.Y()), float(d.Z())), 0.0,
                                      radius_mm=float(cylinder.Radius()), concave=reversed_face,
                                      bbox_min=bbox_min, bbox_max=bbox_max))
            else:
                nodes.append(FaceNode(index, "other", area, bbox_min=bbox_min, bbox_max=bbox_max))

        edge_faces = TopTools_IndexedDataMapOfShapeListOfShape()
        TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, edge_faces)
        adjacency = set()
        for index in range(1, edge_faces.Extent() + 1):
            ids = sorted({face_map.FindIndex(f) for f in edge_faces.FindFromIndex(index)})
            if len(ids) == 2:  # a seam edge lists one face twice; a free edge lists one
                adjacency.add((ids[0], ids[1]))
        return find_pockets(nodes, sorted(adjacency))
    except Exception as exc:  # never let pocket search break the analysis
        logger.warning("Pocket extraction failed: %s", exc)
        return []


def analyze_step_brep(file_path: str) -> Optional[BRepFeatures]:
    """Extract exact hole and orientation features from a STEP file.

    Returns ``None`` when OCP is unavailable or the file cannot be analyzed,
    so the mesh pipeline can proceed unchanged.
    """
    if not OCP_AVAILABLE:
        return None

    try:
        shape = _read_step_shape(file_path)

        # Exact mass properties from the solid model. The STEP reader
        # normalizes units to mm, so these are unit-safe regardless of the
        # file's declared unit (unlike the mesh pipeline's mm assumption).
        volume_props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, volume_props)
        volume_mm3 = abs(float(volume_props.Mass()))

        surface_props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(shape, surface_props)
        surface_area_mm2 = abs(float(surface_props.Mass()))

        box = Bnd_Box()
        # Add() boxes B-spline control polygons and overshot real stock by
        # 20-50% on curved parts; AddOptimal bounds the actual surfaces.
        BRepBndLib.AddOptimal_s(shape, box, True, False)
        # Bnd_Box.Get() returns an unbindable Limits struct on OCP 8.x;
        # CornerMin/CornerMax work on 7.x and 8.x alike.
        lo, hi = box.CornerMin(), box.CornerMax()
        bbox_mm = (hi.X() - lo.X(), hi.Y() - lo.Y(), hi.Z() - lo.Z())

        solid_count = 0
        solid_explorer = TopExp_Explorer(shape, TopAbs_SOLID)
        while solid_explorer.More():
            solid_count += 1
            solid_explorer.Next()
        solid_count = max(solid_count, 1)

        cyl_groups: Dict[Tuple, _CylGroup] = {}
        planar_normals: List[Tuple[Tuple[float, float, float], float]] = []
        face_count = 0
        cylindrical_face_count = 0
        planar_face_count = 0

        explorer = TopExp_Explorer(shape, TopAbs_FACE)
        while explorer.More():
            face = _to_face(explorer.Current())
            explorer.Next()
            face_count += 1

            adaptor = BRepAdaptor_Surface(face)
            surface_type = adaptor.GetType()

            if surface_type == GeomAbs_Cylinder:
                cylindrical_face_count += 1
                # An internal cylindrical face (hole wall) has its outward
                # normal flipped relative to the surface's natural normal.
                if face.Orientation() != TopAbs_REVERSED:
                    continue

                cylinder = adaptor.Cylinder()
                radius = float(cylinder.Radius())
                axis = cylinder.Axis()
                loc = axis.Location()
                direction = axis.Direction()
                dx, dy, dz = float(direction.X()), float(direction.Y()), float(direction.Z())
                folded = _fold_direction(dx, dy, dz)

                # Point on the axis closest to the origin — sign-invariant,
                # so both half-cylinders of one hole share a key.
                px, py, pz = float(loc.X()), float(loc.Y()), float(loc.Z())
                dot = px * dx + py * dy + pz * dz
                axis_point = (px - dot * dx, py - dot * dy, pz - dot * dz)

                key = (
                    round(folded[0], 3), round(folded[1], 3), round(folded[2], 3),
                    round(axis_point[0], 2), round(axis_point[1], 2), round(axis_point[2], 2),
                    round(radius, 2),
                )
                group = cyl_groups.setdefault(key, _CylGroup(radius=radius, direction=folded))

                try:
                    umin, umax, vmin, vmax = BRepTools.UVBounds_s(face)
                    group.sweep_rad += abs(umax - umin)
                    group.depth = max(group.depth, abs(vmax - vmin))
                except Exception:
                    # Without UV bounds, still count the face toward a sweep.
                    group.sweep_rad += math.pi
                group.face_count += 1

            elif surface_type == GeomAbs_Plane:
                planar_face_count += 1
                try:
                    plane = adaptor.Plane()
                    normal = plane.Axis().Direction()
                    planar_normals.append(
                        (
                            _fold_direction(float(normal.X()), float(normal.Y()), float(normal.Z())),
                            _face_area(face),
                        )
                    )
                except Exception:
                    continue

        holes: List[Dict[str, Any]] = []
        for group in cyl_groups.values():
            if group.sweep_rad < _FULL_SWEEP_RAD:
                continue  # partial internal radius, not a drilled/bored hole
            holes.append(
                {
                    "diameter_mm": round(group.radius * 2.0, 2),
                    "depth_mm": round(group.depth, 2),
                    "axis": [round(c, 4) for c in group.direction],
                }
            )
        holes.sort(key=lambda h: h["diameter_mm"])
        holes = holes[:_MAX_HOLES]

        hole_axes = [tuple(h["axis"]) for h in holes]
        hole_direction_count = max(1, _cluster_directions(hole_axes)) if hole_axes else 1

        planar_area_mm2 = sum(area for _, area in planar_normals)
        significant_area = planar_area_mm2 * 0.01
        planar_clusters = _cluster_directions(
            [d for d, area in planar_normals if area >= significant_area]
        )

        # Orientations the part must be presented to the spindle: holes give
        # a hard lower bound, but milled faces need presenting too. A plain
        # block has ~3 folded planar clusters yet machines in 1-2 setups, so
        # discount the planar count by the two clusters any billet's opposed
        # faces contribute for free.
        machining_direction_count = min(
            12, max(hole_direction_count, planar_clusters - 2, 1)
        )
        # Radial features around one axis (housings turned from bar with
        # cross holes at 45/60/90 deg) are indexed on a 4th axis or angle
        # plate — not 5-axis work. The optics housing (7 directions, all in
        # one plane + its normal) priced 2x over vendors who all quoted
        # 2-6 setups (median 4) on 3/4-axis machines.
        all_dirs = hole_axes + [d for d, area in planar_normals if area >= significant_area]
        if machining_direction_count > 4 and _single_index_axis(all_dirs):
            machining_direction_count = 4

        return BRepFeatures(
            hole_count=len(holes),
            hole_diameters_mm=[h["diameter_mm"] for h in holes],
            holes=holes,
            machining_direction_count=machining_direction_count,
            planar_normal_clusters=planar_clusters,
            face_count=face_count,
            cylindrical_face_count=cylindrical_face_count,
            planar_face_count=planar_face_count,
            volume_mm3=volume_mm3,
            surface_area_mm2=surface_area_mm2,
            bbox_mm=bbox_mm,
            solid_count=solid_count,
            planar_area_mm2=planar_area_mm2,
            pockets=_extract_pockets(shape),
        )
    except Exception as exc:
        logger.warning("B-rep analysis failed for %s: %s", file_path, exc)
        return None
