"""Geometry analysis service for CAD files."""
import time
import asyncio
import logging
import os
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Optional, Dict, Any
from pathlib import Path
import tempfile
from datetime import datetime
import numpy as np

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.models import CADFile, GeometryAnalysis, ProcessingStatus
from app.core.cache import cache
from app.core.config import settings
from app.services.storage import storage

logger = logging.getLogger(__name__)

# CAD analysis runs in worker processes so the CPU/RAM-heavy mesh and B-rep
# work never stalls the API event loop (GIL) or crashes the web process (OOM).
# The pool doubles as a queue: at most GEOMETRY_WORKERS analyses run at once.
_pool: Optional[ProcessPoolExecutor] = None


def _get_pool() -> ProcessPoolExecutor:
    global _pool
    if _pool is None:
        _pool = ProcessPoolExecutor(max_workers=settings.GEOMETRY_WORKERS)
    return _pool


def shutdown_pool() -> None:
    """Terminate geometry workers; called on app shutdown."""
    global _pool
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None


def _analyze_in_worker(
    file_path: str,
    file_format: str,
    thumbnail_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Entry point executed inside a geometry worker process."""
    return GeometryProcessor()._analyze_sync(file_path, file_format, thumbnail_path)


def _render_thumbnail(mesh, out_path: str) -> None:
    """Shaded isometric PNG of the mesh for list views. Best-effort only."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    triangles = mesh.vertices[mesh.faces]
    if len(triangles) > 4000:
        triangles = triangles[:: len(triangles) // 4000 + 1]

    fig = plt.figure(figsize=(2.2, 2.2), dpi=100)
    ax = fig.add_subplot(111, projection="3d")
    ax.add_collection3d(
        Poly3DCollection(triangles, facecolor="#8ec8ea", edgecolor="#2c4a63", linewidths=0.15)
    )
    center = mesh.bounds.mean(axis=0)
    radius = float(np.max(mesh.bounds[1] - mesh.bounds[0])) / 2 or 1.0
    ax.set_xlim(center[0] - radius, center[0] + radius)
    ax.set_ylim(center[1] - radius, center[1] + radius)
    ax.set_zlim(center[2] - radius, center[2] + radius)
    ax.set_axis_off()
    ax.view_init(elev=22, azim=-55)
    fig.savefig(out_path, transparent=True, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


class GeometryProcessor:
    """Processes CAD files to extract geometry metrics."""
    
    def __init__(self):
        self._trimesh = None
    
    def _get_trimesh(self):
        """Lazy load trimesh to avoid startup overhead."""
        if self._trimesh is None:
            import trimesh
            self._trimesh = trimesh
        return self._trimesh
    
    async def analyze_file(
        self,
        file_path: str,
        file_format: str,
        thumbnail_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Analyze CAD file and extract geometry metrics.

        Runs in a worker process so heavy analysis never blocks the API.
        """
        global _pool
        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(
                _get_pool(),
                _analyze_in_worker,
                file_path,
                file_format,
                thumbnail_path,
            )
        except BrokenProcessPool:
            # A worker died (e.g. OOM-killed on a pathological file). The
            # pool is unusable after this, so discard it — the next analysis
            # lazily creates a fresh one. Only this file fails.
            _pool = None
            raise
    
    def _analyze_sync(
        self,
        file_path: str,
        file_format: str,
        thumbnail_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Synchronous geometry analysis."""
        start_time = time.time()
        trimesh = self._get_trimesh()

        try:
            # Load mesh
            if file_format == 'step':
                mesh = self._load_step_file(file_path)
            else:
                mesh = trimesh.load(file_path)
            
            # Ensure we have a mesh
            if isinstance(mesh, trimesh.Scene):
                # Combine all geometries in scene
                mesh = mesh.dump(concatenate=True)
            
            if not isinstance(mesh, trimesh.Trimesh):
                raise ValueError(f"Could not load mesh from file")
            
            # Process mesh
            mesh.fix_normals()
            
            # Extract metrics (convert to cm for consistency)
            # Assuming input is in mm (common for CAD)
            scale_factor = 0.1  # mm to cm
            
            volume_cm3 = abs(mesh.volume) * (scale_factor ** 3)
            surface_area_cm2 = mesh.area * (scale_factor ** 2)

            # Bounding box
            bounds = mesh.bounds * scale_factor
            bbox_dimensions = bounds[1] - bounds[0]
            bbox_x, bbox_y, bbox_z = bbox_dimensions
            bounding_box_volume = float(np.prod(bbox_dimensions))

            # trimesh volume is meaningless on open/self-intersecting meshes
            # (concatenated assembly shells) and was observed exceeding the
            # bounding box. The convex hull is a true upper bound for any
            # solid, so clamp to it — downstream removal volume and material
            # weight both depend on this.
            try:
                hull_volume_cm3 = float(mesh.convex_hull.volume) * (scale_factor ** 3)
            except Exception:
                hull_volume_cm3 = bounding_box_volume
            if hull_volume_cm3 > 0 and volume_cm3 > hull_volume_cm3:
                logger.warning(
                    "Mesh volume %.1f cm3 exceeds convex hull %.1f cm3; clamping",
                    volume_cm3, hull_volume_cm3,
                )
                volume_cm3 = hull_volume_cm3

            # Hole detection: cluster boundary loops and fit circle radii,
            # falling back to genus for watertight meshes.
            hole_count, hole_diameters_mm = self._detect_holes(mesh)

            # Wall thickness estimation (simplified)
            min_wall_thickness = self._estimate_min_wall_thickness(mesh, scale_factor)

            # Thumbnail for list views — never fail the analysis over it.
            if thumbnail_path:
                try:
                    Path(thumbnail_path).parent.mkdir(parents=True, exist_ok=True)
                    _render_thumbnail(mesh, thumbnail_path)
                except Exception:
                    logger.debug("Thumbnail render failed", exc_info=True)

            # STEP files carry an exact boundary representation — prefer
            # B-rep features AND exact mass properties over mesh heuristics.
            analysis_library = "trimesh"
            machining_direction_count = None
            brep_hole_data = None
            solid_count = None
            face_count = None
            planar_area_mm2 = None
            brep_pocket_data = None
            if file_format == "step":
                from app.services.brep import analyze_step_brep

                brep = analyze_step_brep(file_path)
                if brep is None:
                    # Distinct from legacy plain 'trimesh' STEP rows (written
                    # while an OCP 8 API break silently disabled B-rep), so
                    # the startup janitor retries those once, not these forever.
                    analysis_library = "trimesh-brep-failed"
                else:
                    hole_count = brep.hole_count
                    hole_diameters_mm = brep.hole_diameters_mm or None
                    machining_direction_count = brep.machining_direction_count
                    brep_hole_data = brep.holes or None
                    solid_count = brep.solid_count
                    face_count = brep.face_count
                    planar_area_mm2 = brep.planar_area_mm2 or None
                    brep_pocket_data = brep.pockets or None
                    analysis_library = "trimesh+ocp-brep"

                    # Exact solid volume/area/bbox (mm from OCC → cm) replace
                    # the tessellation-derived values, which are unreliable on
                    # multi-body or non-watertight files.
                    if brep.volume_mm3 > 0:
                        volume_cm3 = brep.volume_mm3 * 1e-3
                        analysis_library = "ocp-brep-exact"
                    if brep.surface_area_mm2 > 0:
                        surface_area_cm2 = brep.surface_area_mm2 * 1e-2
                    if all(d > 0 for d in brep.bbox_mm):
                        bbox_x, bbox_y, bbox_z = (d * 0.1 for d in brep.bbox_mm)
                        bounding_box_volume = float(bbox_x * bbox_y * bbox_z)

            # A part modelled tilted in its file (a flat ring rotated 12° about
            # X read 113 mm tall instead of 34.5) inflates the axis-aligned
            # box, and every stock/removal number with it. Shops square the
            # part up first, so use the oriented box when it is drastically
            # smaller. Organic shapes whose OBB is merely diagonal (~70% of
            # the AABB) still get bought as axis-aligned stock, hence 0.5.
            # ponytail: trimesh OBB heuristic, true min-stock search if it misfires.
            try:
                obb = sorted(float(e) * scale_factor for e in mesh.bounding_box_oriented.primitive.extents)
                if obb[0] > 0 and obb[0] * obb[1] * obb[2] < 0.5 * bounding_box_volume:
                    bbox_z, bbox_y, bbox_x = obb
                    bounding_box_volume = obb[0] * obb[1] * obb[2]
                    analysis_library += "+obb"
            except Exception:
                logger.debug("Oriented bounding box failed", exc_info=True)

            # Derived metrics — computed after the exact-geometry override so
            # complexity and removal ratio never mix mesh and B-rep sources.
            complexity_score = (
                (surface_area_cm2 ** 1.5) / volume_cm3
                if volume_cm3 > 0 and surface_area_cm2 > 0
                else 0
            )
            removal_ratio = (
                volume_cm3 / bounding_box_volume if bounding_box_volume > 0 else 0
            )

            analysis_time = time.time() - start_time

            return {
                "volume": round(volume_cm3, 4),
                "surface_area": round(surface_area_cm2, 4),
                "bbox_x": round(float(bbox_x), 4),
                "bbox_y": round(float(bbox_y), 4),
                "bbox_z": round(float(bbox_z), 4),
                "bounding_box_volume": round(bounding_box_volume, 4),
                "min_wall_thickness": round(min_wall_thickness, 2) if min_wall_thickness else None,
                "hole_count": hole_count,
                "hole_diameters_mm": hole_diameters_mm,
                "machining_direction_count": machining_direction_count,
                "brep_hole_data": brep_hole_data,
                "solid_count": solid_count,
                "face_count": face_count,
                "planar_area_cm2": round(planar_area_mm2 / 100.0, 4) if planar_area_mm2 else None,
                "brep_pocket_data": brep_pocket_data,
                "complexity_score": round(complexity_score, 4),
                "removal_ratio": round(removal_ratio, 4),
                "triangle_count": len(mesh.faces),
                "vertex_count": len(mesh.vertices),
                "analysis_time_seconds": round(analysis_time, 3),
                "analysis_library": analysis_library,
            }
            
        except Exception as e:
            logger.error(f"Geometry analysis failed: {e}")
            raise
    
    def _load_step_file(self, file_path: str):
        """Load STEP file using cascadio for OpenCASCADE support."""
        trimesh = self._get_trimesh()
        
        # Try using cascadio for STEP file loading
        try:
            import cascadio
            import os
            
            # Create a temp OBJ file path
            obj_path = file_path + ".obj"
            
            try:
                # Convert STEP to OBJ format using file paths (cascadio API)
                cascadio.step_to_obj(file_path, obj_path)
                
                # Load the OBJ file with trimesh
                mesh = trimesh.load(obj_path)
                
                return mesh
            finally:
                # Clean up temp files
                if os.path.exists(obj_path):
                    os.remove(obj_path)
                # Also remove potential MTL file
                mtl_path = obj_path.replace('.obj', '.mtl')
                if os.path.exists(mtl_path):
                    os.remove(mtl_path)
                    
        except ImportError:
            logger.warning("cascadio not available, trying direct trimesh load")
        except Exception as e:
            logger.warning(f"cascadio STEP load failed: {e}, trying trimesh")
        
        # Fallback to trimesh's native loader
        try:
            mesh = trimesh.load(file_path)
            return mesh
        except Exception as e:
            logger.warning(f"Direct STEP load failed: {e}")
            raise ValueError(
                "STEP file loading requires OpenCASCADE. "
                "Please install with: pip install cascadio"
            )
    
    def _detect_holes(self, mesh) -> tuple:
        """
        Detect holes and estimate their diameters.

        Two complementary signals:
        - Open boundary loops: clustered into connected loops; near-circular
          loops are fit with a radius so hole size can drive drilling cost.
        - Genus (for watertight meshes): through-holes in a closed mesh show
          up as handles (V - E + F = 2 - 2g), not boundary loops.

        Returns (hole_count, hole_diameters_mm or None).
        """
        hole_count = 0
        diameters_mm: list = []
        try:
            loops = self._boundary_loops(mesh)
            for loop_vertices in loops:
                points = mesh.vertices[loop_vertices]
                center = points.mean(axis=0)
                radii = np.linalg.norm(points - center, axis=1)
                mean_radius = float(radii.mean())
                if mean_radius <= 0:
                    continue
                # Near-circular loop => treat as a drilled/bored hole.
                if float(radii.std()) / mean_radius < 0.25:
                    hole_count += 1
                    diameters_mm.append(round(mean_radius * 2.0, 2))
                else:
                    # Irregular opening still costs a machining feature.
                    hole_count += 1
        except Exception:
            logger.debug("Boundary-loop hole detection failed", exc_info=True)

        try:
            if mesh.is_watertight:
                genus = max(0, int(round((2 - mesh.euler_number) / 2)))
                hole_count += genus
        except Exception:
            pass

        hole_count = min(hole_count, 200)
        diameters_mm = sorted(diameters_mm)[:200]
        return hole_count, (diameters_mm if diameters_mm else None)

    def _boundary_loops(self, mesh) -> list:
        """Group open boundary edges into connected vertex loops."""
        # Edges referenced by exactly one face are boundary edges.
        edges = mesh.edges_sorted
        unique_edges, counts = np.unique(edges, axis=0, return_counts=True)
        boundary = unique_edges[counts == 1]
        if len(boundary) < 3:
            return []

        # Union-find over boundary vertices to split edges into loops.
        parent: dict = {}

        def find(v):
            root = v
            while parent.get(root, root) != root:
                root = parent[root]
            while parent.get(v, v) != v:
                parent[v], v = root, parent[v]
            return root

        for a, b in boundary:
            a, b = int(a), int(b)
            parent.setdefault(a, a)
            parent.setdefault(b, b)
            parent[find(a)] = find(b)

        clusters: dict = {}
        for a, b in boundary:
            root = find(int(a))
            clusters.setdefault(root, set()).update((int(a), int(b)))

        # A closed loop needs at least 3 vertices.
        return [np.array(sorted(vs)) for vs in clusters.values() if len(vs) >= 3]
    
    def _estimate_min_wall_thickness(
        self, 
        mesh, 
        scale_factor: float
    ) -> Optional[float]:
        """
        Estimate minimum wall thickness using ray casting.

        Sampling is seeded so re-processing the same file always yields the
        same thickness (and therefore the same DFM penalties and price).
        """
        try:
            trimesh = self._get_trimesh()
            # Seeded surface sampling keeps quotes reproducible.
            points, face_idx = trimesh.sample.sample_surface(mesh, 500, seed=42)
            normals = mesh.face_normals[face_idx]
            
            # Cast rays inward from surface points
            thicknesses = []
            
            for point, normal in zip(points[:100], normals[:100]):
                # Cast ray inward
                inward_dir = -normal
                
                # Find intersection with opposite wall
                locations, index_ray, index_tri = mesh.ray.intersects_location(
                    ray_origins=[point + inward_dir * 0.01],
                    ray_directions=[inward_dir]
                )
                
                if len(locations) > 0:
                    # Distance to nearest opposite wall
                    distances = np.linalg.norm(locations - point, axis=1)
                    if len(distances) > 0:
                        thicknesses.append(np.min(distances))
            
            if thicknesses:
                # Convert to mm and return minimum
                min_thickness = np.percentile(thicknesses, 5) * scale_factor * 10
                return float(min_thickness) if min_thickness > 0.1 else None
            
            return None
        except Exception:
            return None


# Global processor instance
geometry_processor = GeometryProcessor()


async def process_cad_file(
    db: AsyncSession,
    cad_file: CADFile
) -> GeometryAnalysis:
    """
    Process CAD file and create geometry analysis.
    
    Uses caching to avoid reprocessing identical files.
    """
    # Check cache first. A missing thumbnail forces one re-analysis so parts
    # processed before thumbnails existed self-heal on their next upload.
    cache_key = cache.geometry_key(cad_file.file_hash)
    cached_data = await cache.get(cache_key)
    thumbnail_file = Path(settings.UPLOAD_DIR) / "thumbnails" / f"{cad_file.file_hash}.png"

    if cached_data and thumbnail_file.exists():
        logger.info(f"Using cached geometry for {cad_file.file_hash}")
        analysis_data = cached_data
    else:
        # Update status to processing
        cad_file.processing_status = ProcessingStatus.PROCESSING
        await db.commit()
        
        try:
            # Thumbnails are keyed by content hash, so duplicate uploads reuse
            # the image rendered on first analysis.
            thumbnail_path = str(
                Path(settings.UPLOAD_DIR) / "thumbnails" / f"{cad_file.file_hash}.png"
            )

            # Perform analysis. For remote storage, materialize a temp file first.
            if settings.STORAGE_TYPE == "s3":
                suffix = ".stl" if cad_file.file_format == "stl" else ".step"
                fd, temp_path = tempfile.mkstemp(suffix=suffix)
                os.close(fd)
                try:
                    content = await storage.get(cad_file.file_path)
                    with open(temp_path, "wb") as f:
                        f.write(content)
                    analysis_data = await geometry_processor.analyze_file(
                        temp_path,
                        cad_file.file_format,
                        thumbnail_path,
                    )
                finally:
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
            else:
                analysis_data = await geometry_processor.analyze_file(
                    cad_file.file_path,
                    cad_file.file_format,
                    thumbnail_path,
                )
            
            # Cache the result
            await cache.set(cache_key, analysis_data)
            
        except Exception as e:
            cad_file.processing_status = ProcessingStatus.FAILED
            # The stored value is returned to the client, so keep the raw
            # exception (paths, library internals) in the log only.
            logger.exception("Geometry analysis failed for %s: %s", cad_file.id, e)
            cad_file.processing_error = "Geometry analysis failed for this file."
            await db.commit()
            raise
    
    # Create geometry analysis record
    geometry = GeometryAnalysis(
        cad_file_id=cad_file.id,
        volume=analysis_data["volume"],
        surface_area=analysis_data["surface_area"],
        bbox_x=analysis_data["bbox_x"],
        bbox_y=analysis_data["bbox_y"],
        bbox_z=analysis_data["bbox_z"],
        bounding_box_volume=analysis_data["bounding_box_volume"],
        min_wall_thickness=analysis_data.get("min_wall_thickness"),
        hole_count=analysis_data.get("hole_count", 0),
        hole_diameters_mm=analysis_data.get("hole_diameters_mm"),
        machining_direction_count=analysis_data.get("machining_direction_count"),
        brep_hole_data=analysis_data.get("brep_hole_data"),
        solid_count=analysis_data.get("solid_count"),
        face_count=analysis_data.get("face_count"),
        planar_area_cm2=analysis_data.get("planar_area_cm2"),
        brep_pocket_data=analysis_data.get("brep_pocket_data"),
        complexity_score=analysis_data["complexity_score"],
        removal_ratio=analysis_data["removal_ratio"],
        triangle_count=analysis_data.get("triangle_count"),
        vertex_count=analysis_data.get("vertex_count"),
        analysis_time_seconds=analysis_data.get("analysis_time_seconds"),
        analysis_library=analysis_data.get("analysis_library"),
    )
    
    db.add(geometry)
    
    # Update CAD file status
    cad_file.processing_status = ProcessingStatus.COMPLETED
    cad_file.processed_at = datetime.utcnow()
    
    await db.commit()
    await db.refresh(geometry)
    
    return geometry


async def get_geometry_analysis(
    db: AsyncSession,
    cad_file_id: str
) -> GeometryAnalysis | None:
    """Get geometry analysis for a CAD file."""
    query = select(GeometryAnalysis).where(
        GeometryAnalysis.cad_file_id == cad_file_id
    )
    result = await db.execute(query)
    return result.scalar_one_or_none()


# Import at end to avoid circular import
from datetime import datetime


async def recover_interrupted_processing() -> None:
    """Requeue CAD files stranded mid-processing by a crash or restart.

    Geometry analysis runs as an in-process background task; if the server
    dies while a file is PROCESSING (or before a PENDING task ever ran), the
    file would otherwise stay stuck forever. Called once at startup.
    """
    from datetime import timedelta
    from sqlalchemy import or_, and_
    from app.core.database import get_db_session

    try:
        async with get_db_session() as db:
            stale_cutoff = datetime.utcnow() - timedelta(minutes=10)
            result = await db.execute(
                select(CADFile).where(
                    or_(
                        CADFile.processing_status == ProcessingStatus.PROCESSING,
                        and_(
                            CADFile.processing_status == ProcessingStatus.PENDING,
                            CADFile.created_at < stale_cutoff,
                        ),
                    )
                )
            )
            stuck_ids = [cad.id for cad in result.scalars().all()]
    except Exception:
        logger.exception("Stuck-processing recovery scan failed")
        return

    if not stuck_ids:
        return

    logger.warning("Recovering %d CAD file(s) interrupted mid-processing", len(stuck_ids))
    for file_id in stuck_ids:
        try:
            async with get_db_session() as db:
                cad = await db.get(CADFile, file_id)
                if cad:
                    await process_cad_file(db, cad)
                    logger.info("Recovered geometry processing for file %s", file_id)
        except Exception as exc:
            logger.error("Recovery failed for file %s: %s", file_id, exc)
            try:
                async with get_db_session() as db:
                    cad = await db.get(CADFile, file_id)
                    if cad:
                        cad.processing_status = ProcessingStatus.FAILED
                        cad.processing_error = "Processing was interrupted and the retry failed."
                        await db.commit()
            except Exception:
                logger.exception("Could not mark file %s as failed", file_id)


async def reanalyze_stale_brep_geometry() -> None:
    """Re-run analysis for STEP files processed by an older engine version
    (no face_count: pre exact B-rep, OCP-8-broken, or pre face-time pricing).

    Uploads dedup by user+file hash and reuse the stored geometry row, so
    analyses from older engine versions never self-heal. Rows whose
    analysis_library is 'trimesh+ocp-brep' were produced by a build where OCP
    parsed the file but volume/area still came from the (unreliable) mesh —
    re-analysis converges them to 'ocp-brep-exact' and they are never
    revisited. Plain-'trimesh' STEP rows came from builds where OCP 8 API
    changes made every B-rep call throw; they are retried once too — a real
    parse failure now records 'trimesh-brep-failed' and is left alone.
    Called once at startup, after interrupted-processing recovery.
    """
    from app.core.database import get_db_session

    try:
        async with get_db_session() as db:
            result = await db.execute(
                select(GeometryAnalysis.id, GeometryAnalysis.cad_file_id)
                .join(CADFile, CADFile.id == GeometryAnalysis.cad_file_id)
                .where(
                    # face_count arrived after these engine versions, so a
                    # NULL marks every STEP row older than the current one.
                    GeometryAnalysis.face_count.is_(None),
                    # Prefix match: the OBB step can append "+obb".
                    ~GeometryAnalysis.analysis_library.like("trimesh-brep-failed%"),
                    CADFile.file_format == "step",
                    CADFile.processing_status == ProcessingStatus.COMPLETED,
                )
            )
            stale = result.all()
    except Exception:
        logger.exception("Stale-geometry scan failed")
        return

    if not stale:
        return

    logger.warning("Re-analyzing %d geometry row(s) from an older engine version", len(stale))
    for analysis_id, cad_file_id in stale:
        try:
            async with get_db_session() as db:
                cad = await db.get(CADFile, cad_file_id)
                if cad is None:
                    continue
                # Drop the stale row and cached payload so process_cad_file
                # runs a fresh analysis instead of resurrecting old numbers.
                old_row = await db.get(GeometryAnalysis, analysis_id)
                if old_row is not None:
                    await db.delete(old_row)
                    await db.commit()
                await cache.delete(cache.geometry_key(cad.file_hash))
                await process_cad_file(db, cad)
                logger.info("Re-analyzed geometry for file %s", cad_file_id)
        except Exception:
            logger.exception("Re-analysis failed for file %s", cad_file_id)
