"""CAD file upload and management endpoints."""
import uuid
import logging
from typing import List

from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, BackgroundTasks, Request
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db, get_db_session
from app.api.deps import get_current_user
from app.models.models import CADFile, GeometryAnalysis, ProcessingStatus, User
from app.schemas.schemas import (
    CADFileUploadResponse, CADFileResponse, 
    GeometryAnalysisResponse, BoundingBox
)
from app.core.errors import internal_error
from app.services.upload import (
    content_disposition,
    get_cad_file,
    get_cad_file_content,
    upload_cad_file,
)
from app.services.geometry import process_cad_file, get_geometry_analysis
from app.services.dfm import analyze_dfm_from_geometry
from app.services.threads import classify_threaded_holes
from app.services.billing import consume_points, InsufficientPointsError, has_active_subscription
from app.core.config import settings
from app.services.storage import storage
from app.core import ratelimit

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/files",
    tags=["CAD Files"],
    dependencies=[Depends(get_current_user)],
)


@router.post("/upload", response_model=CADFileUploadResponse)
async def upload_file(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Upload a CAD file for analysis.
    
    Supported formats: STEP (.step, .stp), STL (.stl)
    
    The file will be validated, stored, and queued for geometry processing.
    """
    # Per-account ceiling: each upload costs storage, an AV scan and a CAD
    # analysis worker slot. Generous enough for a multi-file drop.
    await ratelimit.enforce(
        request, "files.upload", limit=60, window_seconds=600,
        identifier=str(current_user.id),
    )

    # Subscription gate: free-plan users may only work with the sample part.
    # Upload is the single choke point — everything downstream (pricing,
    # quoting, sharing) needs an uploaded file, so gating here covers it all.
    # It runs inside upload_cad_file, after hashing and before the bytes are
    # stored, so a refused upload no longer leaves an orphaned file.
    is_subscribed = has_active_subscription(current_user)

    def subscription_gate(file_hash: str) -> None:
        if not is_subscribed and file_hash != settings.SAMPLE_PART_SHA256:
            raise HTTPException(
                status_code=402,
                detail=(
                    "subscription_required: Your free plan includes the sample part only. "
                    "Upgrade to quote your own CAD files."
                ),
            )

    cad_file, is_duplicate = await upload_cad_file(
        db, file, current_user.id, gate=subscription_gate
    )

    if is_duplicate:
        return CADFileUploadResponse(
            id=cad_file.id,
            original_filename=cad_file.original_filename,
            file_format=cad_file.file_format,
            file_size=cad_file.file_size,
            file_hash=cad_file.file_hash,
            processing_status=cad_file.processing_status.value,
            message="File already exists. Using cached version.",
        )

    try:
        await consume_points(
            db,
            user_id=current_user.id,
            points=settings.POINTS_COST_UPLOAD_FILE,
            action="file_upload",
            description=f"Uploaded CAD file {cad_file.original_filename}",
            reference_type="cad_file",
            reference_id=str(cad_file.id),
        )
    except InsufficientPointsError:
        # The row rolls back with the request; remove the stored bytes too.
        try:
            await storage.delete(cad_file.file_path)
        except Exception:  # noqa: BLE001 - cleanup must not mask the 402
            logger.warning("Could not remove refused upload %s", cad_file.file_path)
        raise HTTPException(status_code=402, detail="Insufficient points. Please top up to upload new files.")
    
    # Commit the file upload before starting background task
    await db.commit()
    
    # Store file ID for background task (don't use SQLAlchemy object after commit)
    file_id = cad_file.id
    
    # Queue geometry processing in background
    async def process_geometry():
        try:
            async with get_db_session() as session:
                cad = await get_cad_file(session, file_id, current_user.id)
                if cad:
                    await process_cad_file(session, cad)
                    logger.info(f"Geometry processing completed for file {file_id}")
                else:
                    logger.error(f"CAD file {file_id} not found for processing")
        except Exception as e:
            logger.error(f"Geometry processing error for file {file_id}: {e}")
            # Update file status to failed
            try:
                async with get_db_session() as session:
                    cad = await get_cad_file(session, file_id, current_user.id)
                    if cad:
                        cad.processing_status = ProcessingStatus.FAILED
                        # Client-visible field: keep the raw exception in logs.
                        cad.processing_error = "Geometry analysis failed for this file."
                        await session.commit()
            except Exception as inner_e:
                logger.error(f"Failed to update error status: {inner_e}")
    
    background_tasks.add_task(process_geometry)
    
    return CADFileUploadResponse(
        id=cad_file.id,
        original_filename=cad_file.original_filename,
        file_format=cad_file.file_format,
        file_size=cad_file.file_size,
        file_hash=cad_file.file_hash,
        processing_status=cad_file.processing_status.value,
        message="File uploaded successfully. Processing started.",
    )


@router.get("/{file_id}", response_model=CADFileResponse)
async def get_file(
    file_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get CAD file details by ID."""
    cad_file = await get_cad_file(db, file_id, current_user.id)
    if not cad_file:
        raise HTTPException(status_code=404, detail="File not found")
    
    return CADFileResponse(
        id=cad_file.id,
        original_filename=cad_file.original_filename,
        file_format=cad_file.file_format,
        file_size=cad_file.file_size,
        file_hash=cad_file.file_hash,
        processing_status=cad_file.processing_status.value,
        processing_error=cad_file.processing_error,
        created_at=cad_file.created_at,
        processed_at=cad_file.processed_at,
    )


@router.get("/{file_id}/geometry", response_model=GeometryAnalysisResponse)
async def get_file_geometry(
    file_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get geometry analysis for a CAD file."""
    # Check file exists
    cad_file = await get_cad_file(db, file_id, current_user.id)
    if not cad_file:
        raise HTTPException(status_code=404, detail="File not found")
    
    # Check processing status
    if cad_file.processing_status == ProcessingStatus.PENDING:
        raise HTTPException(
            status_code=202, 
            detail="File is queued for processing"
        )
    elif cad_file.processing_status == ProcessingStatus.PROCESSING:
        raise HTTPException(
            status_code=202, 
            detail="File is being processed"
        )
    elif cad_file.processing_status == ProcessingStatus.FAILED:
        # The stored error is a raw parser exception (paths, library
        # internals). Log it, hand the user something actionable.
        logger.warning(
            "Geometry unavailable for file %s: %s", cad_file.id, cad_file.processing_error
        )
        raise HTTPException(
            status_code=422,
            detail="We could not analyze this CAD file. Try re-exporting it, or upload a different file.",
        )
    
    # Get geometry
    geometry = await get_geometry_analysis(db, file_id)
    if not geometry:
        raise HTTPException(status_code=404, detail="Geometry analysis not found")

    thread_count, _ = classify_threaded_holes(getattr(geometry, "hole_diameters_mm", None))

    return GeometryAnalysisResponse(
        id=geometry.id,
        cad_file_id=geometry.cad_file_id,
        estimated_thread_count=thread_count,
        volume=geometry.volume,
        surface_area=geometry.surface_area,
        bounding_box=BoundingBox(
            x=geometry.bbox_x,
            y=geometry.bbox_y,
            z=geometry.bbox_z,
            volume=geometry.bounding_box_volume,
        ),
        min_wall_thickness=geometry.min_wall_thickness,
        hole_count=geometry.hole_count,
        hole_diameters_mm=getattr(geometry, "hole_diameters_mm", None),
        machining_direction_count=getattr(geometry, "machining_direction_count", None),
        brep_hole_data=getattr(geometry, "brep_hole_data", None),
        planar_area_cm2=getattr(geometry, "planar_area_cm2", None),
        brep_pocket_data=getattr(geometry, "brep_pocket_data", None),
        solid_count=getattr(geometry, "solid_count", None),
        complexity_score=geometry.complexity_score,
        removal_ratio=geometry.removal_ratio,
        triangle_count=geometry.triangle_count,
        vertex_count=geometry.vertex_count,
        analysis_time_seconds=geometry.analysis_time_seconds,
        analysis_library=getattr(geometry, "analysis_library", None),
        dfm_analysis=analyze_dfm_from_geometry(geometry),
        created_at=geometry.created_at,
    )


@router.post("/{file_id}/process")
async def trigger_processing(
    file_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Manually trigger geometry processing for a file."""
    cad_file = await get_cad_file(db, file_id, current_user.id)
    if not cad_file:
        raise HTTPException(status_code=404, detail="File not found")
    
    if cad_file.processing_status == ProcessingStatus.PROCESSING:
        raise HTTPException(
            status_code=400, 
            detail="File is already being processed"
        )
    
    try:
        try:
            await consume_points(
                db,
                user_id=current_user.id,
                points=settings.POINTS_COST_TRIGGER_PROCESSING,
                action="manual_geometry_processing",
                description=f"Manual processing for {cad_file.original_filename}",
                reference_type="cad_file",
                reference_id=str(cad_file.id),
            )
        except InsufficientPointsError:
            raise HTTPException(status_code=402, detail="Insufficient points. Please top up to process files.")

        geometry = await process_cad_file(db, cad_file)
        return {
            "status": "completed",
            "geometry_id": str(geometry.id),
        }
    except HTTPException:
        raise
    except Exception as e:
        # Parser exceptions carry absolute paths and library internals.
        raise internal_error(
            e, context="geometry processing",
            public_message="We could not process this CAD file.",
        )


@router.get("/{file_id}/download")
async def download_file(
    file_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Download the original CAD file."""
    cad_file = await get_cad_file(db, file_id, current_user.id)
    if not cad_file:
        raise HTTPException(status_code=404, detail="File not found")

    try:
        content = await get_cad_file_content(cad_file.file_path)
    except Exception:
        raise HTTPException(status_code=404, detail="File not found")

    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={
            # Built through the RFC 6266 helper; interpolating the stored name
            # directly would allow header injection via a crafted filename.
            "Content-Disposition": content_disposition("attachment", cad_file.original_filename),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{file_id}/thumbnail")
async def get_file_thumbnail(
    file_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Small rendered PNG of the part, generated during geometry analysis."""
    from pathlib import Path

    cad_file = await get_cad_file(db, file_id, current_user.id)
    if not cad_file:
        raise HTTPException(status_code=404, detail="File not found")

    thumb = Path(settings.UPLOAD_DIR) / "thumbnails" / f"{cad_file.file_hash}.png"
    if not thumb.exists():
        raise HTTPException(status_code=404, detail="No thumbnail for this file")

    return Response(
        content=thumb.read_bytes(),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.get("/{file_id}/preview")
async def preview_file(
    file_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get a web-viewable version of the CAD file.
    
    - STL files are returned directly.
    - STEP files are converted to GLB format for 3D preview.
    """
    import os
    import tempfile
    
    cad_file = await get_cad_file(db, file_id, current_user.id)
    if not cad_file:
        raise HTTPException(status_code=404, detail="File not found")
    
    # STL files can be served directly
    if cad_file.file_format == 'stl':
        try:
            content = await get_cad_file_content(cad_file.file_path)
        except Exception:
            raise HTTPException(status_code=404, detail="Preview file not found")

        return Response(
            content=content,
            media_type="model/stl",
            headers={
                "Content-Disposition": content_disposition("inline", cad_file.original_filename),
                "X-Content-Type-Options": "nosniff",
            },
        )
    
    # STEP files need to be converted to GLB
    if cad_file.file_format == 'step':
        try:
            import cascadio
            import trimesh

            try:
                step_content = await get_cad_file_content(cad_file.file_path)
            except Exception:
                raise HTTPException(status_code=404, detail="Preview file not found")

            # Create temp STEP + GLB files
            step_fd, step_path = tempfile.mkstemp(suffix='.step')
            glb_fd, glb_path = tempfile.mkstemp(suffix='.glb')
            os.close(step_fd)
            os.close(glb_fd)

            try:
                with open(step_path, 'wb') as f:
                    f.write(step_content)

                # Convert STEP to GLB
                cascadio.step_to_glb(step_path, glb_path)

                glb_content = b""
                if os.path.exists(glb_path):
                    with open(glb_path, 'rb') as f:
                        glb_content = f.read()

                if not glb_content:
                    mesh = trimesh.load(step_path)
                    if isinstance(mesh, trimesh.Scene):
                        mesh = mesh.dump(concatenate=True)
                    glb_content = mesh.export(file_type='glb')

                if not glb_content:
                    raise HTTPException(status_code=500, detail="STEP preview produced empty output")

                return Response(
                    content=glb_content,
                    media_type="model/gltf-binary",
                    headers={
                        "Content-Disposition": content_disposition(
                            "inline", f"{cad_file.original_filename}.glb"
                        ),
                        "X-Content-Type-Options": "nosniff",
                    },
                )
            finally:
                if os.path.exists(step_path):
                    os.remove(step_path)
                if os.path.exists(glb_path):
                    os.remove(glb_path)

        except ImportError:
            raise HTTPException(
                status_code=501,
                detail="STEP preview requires cascadio library"
            )
        except HTTPException:
            raise
        except Exception as e:
            raise internal_error(
                e, context="STEP preview conversion",
                public_message="We could not build a 3D preview for this file.",
            )
    
    raise HTTPException(
        status_code=400,
        detail=f"Preview not supported for format: {cad_file.file_format}"
    )
