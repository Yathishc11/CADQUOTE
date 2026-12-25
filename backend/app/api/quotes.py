"""Pricing and quote endpoints."""
import secrets
import uuid
from typing import List, Optional, Dict, Any
from decimal import Decimal
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete as sql_delete, select
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.errors import internal_error
from app.api.deps import get_current_user
from app.models.models import (
    CADFile, GeometryAnalysis, Material, SurfaceFinish, 
    InspectionLevel, Quote, ProcessingStatus, QuoteStatus, User,
    QuoteAttachment, QuoteTemplate, ToolUsage,
)
from app.schemas.schemas import (
    PricingRequest, PricingResponse, BatchPricingRequest, BatchPricingResponse,
    PriceBreakdown, BoundingBox,
    QuoteCreateRequest, BatchQuoteCreateRequest, BatchQuoteResponse, CombinedQuoteCreateRequest,
    QuoteResponse, QuoteListResponse, VendorMatchSummary,
    VendorMatchPreviewRequest, VendorMatchPreviewResponse,
    QuoteShareResponse, PublicQuoteRespondRequest, QuoteActualsUpdate,
    QuoteVersionItem, QuoteExtendValidityRequest, QuoteRenameRequest, QuoteTemplateRequest, QuoteTemplateResponse,
    QuoteAttachmentResponse, QuoteAttachmentUpdate,
    MaterialResponse, SurfaceFinishResponse, InspectionLevelResponse,
    CADFileResponse,
)
from app.services.catalog import get_for_user
from app.services.pricing import calculate_pricing
from app.services.vendor_matching import match_vendor_for_quote, vendor_match_to_pricing_overrides
from app.services.quote import (
    create_quote,
    get_quote,
    get_quote_by_number,
    list_quotes,
    generate_quote_number,
    predicted_costing_snapshot,
    apply_line_items,
    link_previous_version,
    family_root_id,
    family_filter,
    record_customer_response,
    QuoteRevisionConflict,
)
from app.services.storage import storage
from app.services.tool_usage_store import record_quote_usage
from app.services.document import generate_quote_document, ensure_quote_document
from app.core.config import settings
from app.services.billing import consume_points, InsufficientPointsError

router = APIRouter(tags=["Pricing & Quotes"], dependencies=[Depends(get_current_user)])


@router.post("/quotes/match-vendors", response_model=VendorMatchPreviewResponse)
async def preview_vendor_match(
    request: VendorMatchPreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cad_file = await db.get(CADFile, request.cad_file_id)
    if not cad_file or cad_file.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="CAD file not found")
    if cad_file.processing_status != ProcessingStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="CAD file has not been processed yet")

    geometry_query = select(GeometryAnalysis).where(GeometryAnalysis.cad_file_id == request.cad_file_id)
    geometry_result = await db.execute(geometry_query)
    geometry = geometry_result.scalar_one_or_none()
    if not geometry:
        raise HTTPException(status_code=404, detail="Geometry analysis not found")

    material = await get_for_user(db, Material, request.material_id, current_user.id)
    if not material:
        raise HTTPException(status_code=404, detail="Material not found")

    pricing_overrides: Dict[str, Any] = {}
    if request.machine_name:
        pricing_overrides["machine_name"] = request.machine_name

    match_result = await match_vendor_for_quote(
        db=db,
        geometry=geometry,
        material=material,
        pricing_overrides=pricing_overrides,
        required_certifications=request.required_certifications,
    )

    selected_vendor = None
    if match_result.vendor:
        selected_vendor = VendorMatchSummary(
            vendor_id=match_result.vendor.id,
            vendor_name=match_result.vendor.name,
            score=match_result.score,
            details=match_result.details,
        )

    return VendorMatchPreviewResponse(
        matched=match_result.vendor is not None,
        selected_vendor=selected_vendor,
        details=match_result.details,
    )


def _effective_quote_status(quote: Quote) -> QuoteStatus:
    """Quotes past their validity window are reported (and treated) as expired.

    Accepted and declined are terminal customer responses and never lapse.
    """
    if quote.status in (QuoteStatus.ACCEPTED, QuoteStatus.DECLINED, QuoteStatus.EXPIRED):
        return quote.status
    if quote.valid_until is not None and quote.valid_until < datetime.utcnow():
        return QuoteStatus.EXPIRED
    return quote.status


async def _mark_expired_if_needed(db: AsyncSession, quote: Quote) -> None:
    """Persist the expired state lazily when a stale quote is read."""
    if quote.status != QuoteStatus.EXPIRED and _effective_quote_status(quote) == QuoteStatus.EXPIRED:
        quote.status = QuoteStatus.EXPIRED
        await db.commit()


def _serialize_pricing_overrides(overrides: Any) -> Optional[Dict[str, Any]]:
    """Convert optional override model to a compact dictionary payload."""
    if overrides is None:
        return None
    payload = overrides.model_dump(exclude_none=True)
    return payload or None


async def _vendor_matched_overrides(
    db: AsyncSession,
    geometry: GeometryAnalysis,
    material: Material,
    overrides: Optional[Dict[str, Any]],
):
    """
    Merge the matched vendor's real load and machine rate into pricing
    overrides so instant pricing uses live marketplace data instead of a
    hardcoded default. Explicit user overrides win over matched values.
    """
    match_result = await match_vendor_for_quote(
        db=db,
        geometry=geometry,
        material=material,
        pricing_overrides=overrides,
    )
    effective = dict(overrides or {})
    for key, value in vendor_match_to_pricing_overrides(match_result).items():
        effective.setdefault(key, value)
    return (effective or None), match_result


def _pricing_result_to_response(
    *,
    cad_file: CADFile,
    geometry: GeometryAnalysis,
    material: Material,
    surface_finish: SurfaceFinish,
    inspection_level: InspectionLevel,
    quantity: int,
    pricing_result: Any,
) -> PricingResponse:
    """Convert internal pricing result to API schema."""
    weight_kg = (geometry.volume * material.density) / 1000
    return PricingResponse(
        cad_file_id=cad_file.id,
        file_name=cad_file.original_filename,
        quantity=quantity,
        material=MaterialResponse.model_validate(material),
        surface_finish=SurfaceFinishResponse.model_validate(surface_finish),
        inspection_level=InspectionLevelResponse.model_validate(inspection_level),
        volume_cm3=geometry.volume,
        weight_kg=round(weight_kg, 4),
        bounding_box=BoundingBox(
            x=geometry.bbox_x,
            y=geometry.bbox_y,
            z=geometry.bbox_z,
            volume=geometry.bounding_box_volume,
        ),
        complexity_score=geometry.complexity_score,
        dfm_analysis=(pricing_result.details.get("dfm") or {}).get("analysis"),
        price_breakdown=PriceBreakdown(
            material_cost=pricing_result.material_cost,
            machining_cost=pricing_result.machining_cost,
            finish_cost=pricing_result.finish_cost,
            inspection_cost=pricing_result.inspection_cost,
            subtotal=pricing_result.subtotal,
            margin_factor=pricing_result.details["margin"]["margin_factor"],
            total_price=pricing_result.total_price,
            unit_price=pricing_result.unit_price,
        ),
        estimated_lead_time_days=pricing_result.estimated_lead_time_days,
        pricing_explanation=pricing_result.details,
    )


@router.post("/pricing", response_model=PricingResponse)
async def get_instant_pricing(
    request: PricingRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get instant pricing for a CNC job.
    
    Returns detailed price breakdown with transparent calculations.
    """
    # Fetch all required entities
    cad_file = await db.get(CADFile, request.cad_file_id)
    if not cad_file:
        raise HTTPException(status_code=404, detail="CAD file not found")
    if cad_file.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="CAD file not found")
    
    if cad_file.processing_status != ProcessingStatus.COMPLETED:
        raise HTTPException(
            status_code=400,
            detail="CAD file has not been processed yet"
        )
    
    # Get geometry
    geometry_query = select(GeometryAnalysis).where(
        GeometryAnalysis.cad_file_id == request.cad_file_id
    )
    geometry_result = await db.execute(geometry_query)
    geometry = geometry_result.scalar_one_or_none()
    if not geometry:
        raise HTTPException(status_code=404, detail="Geometry analysis not found")
    
    # Get configuration options
    material = await get_for_user(db, Material, request.material_id, current_user.id)
    if not material:
        raise HTTPException(status_code=404, detail="Material not found")
    
    surface_finish = await get_for_user(db, SurfaceFinish, request.surface_finish_id, current_user.id)
    if not surface_finish:
        raise HTTPException(status_code=404, detail="Surface finish not found")
    
    inspection_level = await get_for_user(db, InspectionLevel, request.inspection_level_id, current_user.id)
    if not inspection_level:
        raise HTTPException(status_code=404, detail="Inspection level not found")
    
    # Calculate pricing with the matched vendor's real load/rate wired in
    effective_overrides, vendor_match = await _vendor_matched_overrides(
        db, geometry, material, _serialize_pricing_overrides(request.pricing_overrides)
    )
    pricing_result = await calculate_pricing(
        db=db,
        geometry=geometry,
        material=material,
        surface_finish=surface_finish,
        inspection_level=inspection_level,
        quantity=request.quantity,
        pricing_overrides=effective_overrides,
        user_id=current_user.id,
    )
    pricing_result.details["vendor_match"] = vendor_match.details

    return _pricing_result_to_response(
        cad_file=cad_file,
        geometry=geometry,
        material=material,
        surface_finish=surface_finish,
        inspection_level=inspection_level,
        quantity=request.quantity,
        pricing_result=pricing_result,
    )


@router.post("/pricing/batch", response_model=BatchPricingResponse)
async def get_batch_pricing(
    request: BatchPricingRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get pricing for multiple CAD files with shared configuration in one request."""
    material = await get_for_user(db, Material, request.material_id, current_user.id)
    if not material:
        raise HTTPException(status_code=404, detail="Material not found")

    surface_finish = await get_for_user(db, SurfaceFinish, request.surface_finish_id, current_user.id)
    if not surface_finish:
        raise HTTPException(status_code=404, detail="Surface finish not found")

    inspection_level = await get_for_user(db, InspectionLevel, request.inspection_level_id, current_user.id)
    if not inspection_level:
        raise HTTPException(status_code=404, detail="Inspection level not found")

    file_query = select(CADFile).where(CADFile.id.in_(request.cad_file_ids), CADFile.user_id == current_user.id)
    file_result = await db.execute(file_query)
    cad_files = list(file_result.scalars().all())
    cad_file_map = {file.id: file for file in cad_files}

    missing_files = [file_id for file_id in request.cad_file_ids if file_id not in cad_file_map]
    if missing_files:
        raise HTTPException(status_code=404, detail="One or more CAD files not found")

    unprocessed_files = [
        str(file.id)
        for file in cad_files
        if file.processing_status != ProcessingStatus.COMPLETED
    ]
    if unprocessed_files:
        raise HTTPException(
            status_code=400,
            detail="One or more CAD files have not been processed yet",
        )

    geometry_query = select(GeometryAnalysis).where(
        GeometryAnalysis.cad_file_id.in_(request.cad_file_ids)
    )
    geometry_result = await db.execute(geometry_query)
    geometries = list(geometry_result.scalars().all())
    geometry_map = {geometry.cad_file_id: geometry for geometry in geometries}

    missing_geometry = [file_id for file_id in request.cad_file_ids if file_id not in geometry_map]
    if missing_geometry:
        raise HTTPException(status_code=404, detail="Geometry analysis not found for one or more files")

    serialized_overrides = _serialize_pricing_overrides(request.pricing_overrides)
    responses: List[PricingResponse] = []

    for cad_file_id in request.cad_file_ids:
        cad_file = cad_file_map[cad_file_id]
        geometry = geometry_map[cad_file_id]
        effective_overrides, vendor_match = await _vendor_matched_overrides(
            db, geometry, material, serialized_overrides
        )
        pricing_result = await calculate_pricing(
            db=db,
            geometry=geometry,
            material=material,
            surface_finish=surface_finish,
            inspection_level=inspection_level,
            quantity=request.quantity,
            pricing_overrides=effective_overrides,
            user_id=current_user.id,
        )
        pricing_result.details["vendor_match"] = vendor_match.details
        responses.append(
            _pricing_result_to_response(
                cad_file=cad_file,
                geometry=geometry,
                material=material,
                surface_finish=surface_finish,
                inspection_level=inspection_level,
                quantity=request.quantity,
                pricing_result=pricing_result,
            )
        )

    return BatchPricingResponse(results=responses, priced_count=len(responses))


@router.post("/quotes/batch", response_model=BatchQuoteResponse, status_code=201)
async def create_batch_quotation(
    request: BatchQuoteCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Create multiple quotes at once with shared configuration.

    All files use the same material, finish, inspection and quantity settings.
    """
    from decimal import Decimal as D
    created = []
    for cad_file_id in request.cad_file_ids:
        try:
            try:
                await consume_points(
                    db,
                    user_id=current_user.id,
                    points=settings.POINTS_COST_CREATE_QUOTE,
                    action="create_quote",
                    description="Created quote from batch quote flow",
                    reference_type="cad_file",
                    reference_id=str(cad_file_id),
                )
            except InsufficientPointsError:
                raise HTTPException(status_code=402, detail="Insufficient points to create quote")

            quote = await create_quote(
                db=db,
                user_id=current_user.id,
                cad_file_id=cad_file_id,
                material_id=request.material_id,
                surface_finish_id=request.surface_finish_id,
                inspection_level_id=request.inspection_level_id,
                quantity=request.quantity,
                customer_id=request.customer_id,
                customer_name=request.customer_name,
                customer_email=request.customer_email,
                customer_company=request.customer_company,
                rfq_number=request.rfq_number,
                part_name=request.part_name,
                part_number=request.part_number,
                revision=request.revision,
                rfq_date=request.rfq_date,
                quote_due_date=request.quote_due_date,
                annual_volume=request.annual_volume,
                batch_size=request.batch_size,
                target_price=request.target_price,
                application=request.application,
                raw_form=request.raw_form,
                raw_size=request.raw_size,
                net_weight_kg=request.net_weight_kg,
                raw_weight_kg=request.raw_weight_kg,
                buy_to_fly_ratio=request.buy_to_fly_ratio,
                requested_surface_finish=request.requested_surface_finish,
                tolerance_notes=request.tolerance_notes,
                hsn_code=request.hsn_code,
                complexity_level=request.complexity_level,
                process_routing=(
                    [item.model_dump() for item in request.process_routing]
                    if request.process_routing
                    else None
                ),
                required_certifications=request.required_certifications,
                price_validity=request.price_validity,
                gst=request.gst,
                delivery=request.delivery,
                payment_terms=request.payment_terms,
                incoterms=request.incoterms,
                tooling_ownership=request.tooling_ownership,
                packaging=request.packaging,
                terms_and_conditions=request.terms_and_conditions,
                dfm_exceptions=request.dfm_exceptions,
                pricing_overrides=_serialize_pricing_overrides(request.pricing_overrides),
                notes=request.notes,
            )
            quote = await get_quote(db, current_user.id, quote.id)
            created.append(_quote_to_response(quote))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    total = sum(D(str(q.total_price)) for q in created)
    return BatchQuoteResponse(quotes=created, total_price=total, quote_count=len(created))


@router.post("/quotes/combined", response_model=QuoteResponse, status_code=201)
async def create_combined_quotation(
    request: CombinedQuoteCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a single quotation that aggregates multiple CAD files into one record."""
    material_cache: Dict[uuid.UUID, Material] = {}
    finish_cache: Dict[uuid.UUID, SurfaceFinish] = {}
    inspection_cache: Dict[uuid.UUID, InspectionLevel] = {}

    total_material_cost = Decimal("0")
    total_machining_cost = Decimal("0")
    total_finish_cost = Decimal("0")
    total_inspection_cost = Decimal("0")
    total_subtotal = Decimal("0")
    total_price = Decimal("0")
    max_lead_time = 0.0

    first_item = request.items[0]
    combined_lines: List[str] = []
    predicted_lines: List[Dict[str, Any]] = []
    usage_lines: List[Dict[str, Any]] = []
    serialized_overrides = _serialize_pricing_overrides(request.pricing_overrides)

    combined_quote_points = settings.POINTS_COST_CREATE_QUOTE * len(request.items)
    try:
        await consume_points(
            db,
            user_id=current_user.id,
            points=combined_quote_points,
            action="create_combined_quote",
            description=f"Created combined quote with {len(request.items)} line items",
            reference_type="combined_quote",
        )
    except InsufficientPointsError:
        raise HTTPException(status_code=402, detail="Insufficient points to create combined quote")

    for item in request.items:
        cad_file = await db.get(CADFile, item.cad_file_id)
        if not cad_file:
            raise HTTPException(status_code=404, detail="CAD file not found")
        if cad_file.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="CAD file not found")

        if cad_file.processing_status != ProcessingStatus.COMPLETED:
            raise HTTPException(status_code=400, detail="One or more CAD files have not been processed yet")

        geometry_query = select(GeometryAnalysis).where(
            GeometryAnalysis.cad_file_id == item.cad_file_id
        )
        geometry_result = await db.execute(geometry_query)
        geometry = geometry_result.scalar_one_or_none()
        if not geometry:
            raise HTTPException(status_code=404, detail="Geometry analysis not found")

        material = material_cache.get(item.material_id)
        if material is None:
            material = await get_for_user(db, Material, item.material_id, current_user.id)
            if not material:
                raise HTTPException(status_code=404, detail="Material not found")
            material_cache[item.material_id] = material

        surface_finish = finish_cache.get(item.surface_finish_id)
        if surface_finish is None:
            surface_finish = await get_for_user(db, SurfaceFinish, item.surface_finish_id, current_user.id)
            if not surface_finish:
                raise HTTPException(status_code=404, detail="Surface finish not found")
            finish_cache[item.surface_finish_id] = surface_finish

        inspection_level = inspection_cache.get(item.inspection_level_id)
        if inspection_level is None:
            inspection_level = await get_for_user(db, InspectionLevel, item.inspection_level_id, current_user.id)
            if not inspection_level:
                raise HTTPException(status_code=404, detail="Inspection level not found")
            inspection_cache[item.inspection_level_id] = inspection_level

        # Match vendors exactly like the pricing preview so the combined
        # quote total equals the grand total shown on screen.
        effective_overrides, _ = await _vendor_matched_overrides(
            db, geometry, material, serialized_overrides
        )
        pricing_result = await calculate_pricing(
            db=db,
            geometry=geometry,
            material=material,
            surface_finish=surface_finish,
            inspection_level=inspection_level,
            quantity=item.quantity,
            pricing_overrides=effective_overrides,
            user_id=current_user.id,
        )

        total_material_cost += Decimal(str(pricing_result.material_cost))
        total_machining_cost += Decimal(str(pricing_result.machining_cost))
        total_finish_cost += Decimal(str(pricing_result.finish_cost))
        total_inspection_cost += Decimal(str(pricing_result.inspection_cost))
        total_subtotal += Decimal(str(pricing_result.subtotal))
        total_price += Decimal(str(pricing_result.total_price))
        max_lead_time = max(max_lead_time, float(pricing_result.estimated_lead_time_days))

        usage_lines.append({
            "cad_file_id": cad_file.id,
            "usage": ((pricing_result.details.get("tooling") or {}).get("tool_list") or {}).get("usage") or [],
        })
        safe_filename = cad_file.original_filename.replace("|", "/")
        predicted_lines.append(
            {"cad_file_id": str(cad_file.id), "file_name": safe_filename,
             **predicted_costing_snapshot(pricing_result.details)}
        )
        # Metadata format (v2): cad_file_id|filename|qty|line_total|material_id|surface_finish_id|inspection_level_id
        # Keep pipe-separated format for backward compatibility with existing parsers.
        combined_lines.append(
            "|".join(
                [
                    str(cad_file.id),
                    safe_filename,
                    str(item.quantity),
                    f"{Decimal(str(pricing_result.total_price)):.2f}",
                    str(item.material_id),
                    str(item.surface_finish_id),
                    str(item.inspection_level_id),
                ]
            )
        )

    margin_factor = float(total_price / total_subtotal) if total_subtotal > 0 else 1.0
    combined_notes = "[COMBINED_FILES]\n" + "\n".join(combined_lines) + "\n[/COMBINED_FILES]"
    final_notes = f"{combined_notes}\n\n{request.notes}" if request.notes else combined_notes

    quote = Quote(
        quote_number=generate_quote_number(),
        user_id=current_user.id,
        customer_name=request.customer_name,
        customer_email=request.customer_email,
        customer_company=request.customer_company,
        rfq_number=request.rfq_number,
        part_name=request.part_name,
        part_number=request.part_number,
        revision=request.revision,
        rfq_date=request.rfq_date,
        quote_due_date=request.quote_due_date,
        annual_volume=request.annual_volume,
        batch_size=request.batch_size,
        target_price=request.target_price,
        application=request.application,
        raw_form=request.raw_form,
        raw_size=request.raw_size,
        net_weight_kg=request.net_weight_kg,
        raw_weight_kg=request.raw_weight_kg,
        buy_to_fly_ratio=request.buy_to_fly_ratio,
        requested_surface_finish=request.requested_surface_finish,
        tolerance_notes=request.tolerance_notes,
        hsn_code=request.hsn_code,
        complexity_level=request.complexity_level,
        process_routing=(
            [item.model_dump() for item in request.process_routing]
            if request.process_routing
            else None
        ),
        cad_file_id=first_item.cad_file_id,
        material_id=first_item.material_id,
        surface_finish_id=first_item.surface_finish_id,
        inspection_level_id=first_item.inspection_level_id,
        quantity=1,
        material_cost=total_material_cost,
        machining_cost=total_machining_cost,
        finish_cost=total_finish_cost,
        inspection_cost=total_inspection_cost,
        subtotal=total_subtotal,
        margin_factor=margin_factor,
        total_price=total_price,
        unit_price=total_price,
        estimated_lead_time_days=max_lead_time,
        predicted_costing={"lines": predicted_lines},
        status=QuoteStatus.GENERATED,
        valid_until=datetime.utcnow() + timedelta(days=settings.QUOTE_VALIDITY_DAYS),
        price_validity=request.price_validity,
        gst=request.gst,
        delivery=request.delivery,
        payment_terms=request.payment_terms,
        incoterms=request.incoterms,
        tooling_ownership=request.tooling_ownership,
        packaging=request.packaging,
        terms_and_conditions=request.terms_and_conditions,
        dfm_exceptions=request.dfm_exceptions,
        notes=final_notes,
    )

    apply_line_items(quote, [item.model_dump() for item in request.line_items] if request.line_items else None)
    try:
        await link_previous_version(db, current_user.id, quote, request.previous_version_id)
    except QuoteRevisionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    from app.services.customers import link_quote_customer

    await link_quote_customer(db, quote, customer_id=request.customer_id)

    db.add(quote)
    await db.flush()  # assigns quote.id for the tool-usage rows
    await record_quote_usage(db, quote_id=quote.id, root_id=family_root_id(quote),
                             user_id=current_user.id, lines=usage_lines)
    await db.commit()
    await db.refresh(quote)
    quote = await get_quote(db, current_user.id, quote.id)
    return _quote_to_response(quote)

@router.post("/quotes", response_model=QuoteResponse, status_code=201)
async def create_quotation(
    request: QuoteCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Create a formal quotation.
    
    This generates a quote with a unique ID and creates a PDF document.
    """
    try:
        await consume_points(
            db,
            user_id=current_user.id,
            points=settings.POINTS_COST_CREATE_QUOTE,
            action="create_quote",
            description="Created quote",
            reference_type="cad_file",
            reference_id=str(request.cad_file_id),
        )
    except InsufficientPointsError:
        raise HTTPException(status_code=402, detail="Insufficient points to create quote")

    try:
        quote = await create_quote(
            db=db,
            user_id=current_user.id,
            cad_file_id=request.cad_file_id,
            material_id=request.material_id,
            surface_finish_id=request.surface_finish_id,
            inspection_level_id=request.inspection_level_id,
            quantity=request.quantity,
            customer_id=request.customer_id,
            # No fallback to the shop owner's own name: a quote with no
            # customer stays blank instead of reading "Prepared for" the seller.
            customer_name=request.customer_name,
            customer_email=request.customer_email,
            customer_company=request.customer_company or current_user.company_name,
            rfq_number=request.rfq_number,
            part_name=request.part_name,
            part_number=request.part_number,
            revision=request.revision,
            rfq_date=request.rfq_date,
            quote_due_date=request.quote_due_date,
            annual_volume=request.annual_volume,
            batch_size=request.batch_size,
            target_price=request.target_price,
            application=request.application,
            raw_form=request.raw_form,
            raw_size=request.raw_size,
            net_weight_kg=request.net_weight_kg,
            raw_weight_kg=request.raw_weight_kg,
            buy_to_fly_ratio=request.buy_to_fly_ratio,
            requested_surface_finish=request.requested_surface_finish,
            tolerance_notes=request.tolerance_notes,
            hsn_code=request.hsn_code,
            complexity_level=request.complexity_level,
            process_routing=(
                [item.model_dump() for item in request.process_routing]
                if request.process_routing
                else None
            ),
            required_certifications=request.required_certifications,
            price_validity=request.price_validity,
            gst=request.gst,
            delivery=request.delivery,
            payment_terms=request.payment_terms,
            incoterms=request.incoterms,
            tooling_ownership=request.tooling_ownership,
            packaging=request.packaging,
            terms_and_conditions=request.terms_and_conditions,
            dfm_exceptions=request.dfm_exceptions,
            pricing_overrides=_serialize_pricing_overrides(request.pricing_overrides),
            notes=request.notes,
            line_items=[item.model_dump() for item in request.line_items] if request.line_items else None,
            previous_version_id=request.previous_version_id,
        )
    except QuoteRevisionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    quote = await get_quote(db, current_user.id, quote.id)
    return _quote_to_response(quote)


@router.get("/quotes", response_model=List[QuoteListResponse])
async def list_quotations(
    # Bounded: a negative value used to reach Postgres as a 500 and an
    # arbitrary limit dumped the whole table in one response.
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all quotations."""
    quotes = await list_quotes(db, current_user.id, skip=skip, limit=limit)
    return [
        QuoteListResponse(
            id=q.id,
            quote_number=q.quote_number,
            title=q.title,
            version=q.version or 1,
            cad_file_id=q.cad_file_id,
            customer_name=q.customer_name,
            total_price=q.total_price,
            status=_effective_quote_status(q).value,
            valid_until=q.valid_until,
            created_at=q.created_at,
            responded_at=q.responded_at,
            customer_response_note=q.customer_response_note,
        )
        for q in quotes
    ]


@router.get("/quotes/{quote_id}", response_model=QuoteResponse)
async def get_quotation(
    quote_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get quotation by ID."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")

    await _mark_expired_if_needed(db, quote)
    return _quote_to_response(quote)


@router.get("/quotes/number/{quote_number}", response_model=QuoteResponse)
async def get_quotation_by_number(
    quote_number: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get quotation by quote number."""
    quote = await get_quote_by_number(db, current_user.id, quote_number)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")

    await _mark_expired_if_needed(db, quote)
    return _quote_to_response(quote)


@router.post("/quotes/{quote_id}/pdf")
async def generate_quote_pdf(
    quote_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate PDF document for a quote."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    
    try:
        pdf_path = await generate_quote_document(db, quote, issuer=current_user)
        return {"pdf_path": pdf_path, "message": "PDF generated successfully"}
    except Exception as e:
        raise internal_error(
            e, context="quote PDF generation",
            public_message="We could not generate the quote PDF.",
        )


@router.get("/quotes/{quote_id}/pdf/download")
async def download_quote_pdf(
    quote_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Download the PDF document for a quote."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")

    try:
        pdf_path = await ensure_quote_document(db, quote, issuer=current_user)
    except Exception as e:
        raise internal_error(
            e, context="quote PDF generation",
            public_message="We could not generate the quote PDF.",
        )

    return FileResponse(
        path=pdf_path,
        filename=f"{quote.quote_number}.pdf",
        media_type="application/pdf",
    )


@router.get("/quotes/{quote_id}/pdf/preview")
async def preview_quote_pdf(
    quote_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Preview the PDF document inline for a quote."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")

    try:
        pdf_path = await ensure_quote_document(db, quote, issuer=current_user)
    except Exception as e:
        raise internal_error(
            e, context="quote PDF generation",
            public_message="We could not generate the quote PDF.",
        )

    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{quote.quote_number}.pdf"'},
    )


@router.put("/quotes/{quote_id}/actuals", response_model=QuoteResponse)
async def record_quote_actuals(
    quote_id: uuid.UUID,
    request: QuoteActualsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record machinist-corrected costing values against the engine's
    prediction. These pairs are the dataset pricing coefficients get
    calibrated against."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")

    values = request.model_dump(exclude_none=True)
    if not values:
        raise HTTPException(status_code=400, detail="No actual values provided")

    values["recorded_at"] = datetime.utcnow().isoformat()
    # Merge over any earlier recording so partial corrections accumulate.
    quote.actual_costing = {**(quote.actual_costing or {}), **values}
    await db.commit()

    quote = await get_quote(db, current_user.id, quote.id)
    return _quote_to_response(quote)


@router.post("/quotes/{quote_id}/share", response_model=QuoteShareResponse)
async def share_quote(
    quote_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create (or return) the share token for the customer-facing quote page."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")

    changed = False
    if not quote.share_token:
        quote.share_token = secrets.token_urlsafe(24)
        changed = True

    # Sharing the link IS delivering the quote — advance the lifecycle, but
    # never overwrite a terminal customer response or expiry.
    if quote.status in (QuoteStatus.DRAFT, QuoteStatus.GENERATED):
        quote.status = QuoteStatus.SENT
        changed = True

    if changed:
        await db.commit()
        await db.refresh(quote)

    return QuoteShareResponse(quote_id=quote.id, share_token=quote.share_token)


@router.delete("/quotes/{quote_id}", status_code=204)
async def delete_quotation(
    quote_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a quote with all its versions and drawings. A family where any
    version has a customer response is a business record and is kept."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    root_id = family_root_id(quote)
    family = (await db.execute(
        select(Quote).where(Quote.user_id == current_user.id, family_filter(root_id))
    )).scalars().all()
    if any(q.status in (QuoteStatus.ACCEPTED, QuoteStatus.DECLINED) for q in family):
        raise HTTPException(
            status_code=409,
            detail="This quote has a customer response and can't be deleted",
        )

    attachments = (await db.execute(
        select(QuoteAttachment).where(QuoteAttachment.user_id == current_user.id, QuoteAttachment.quote_root_id == root_id)
    )).scalars().all()
    for attachment in attachments:
        await storage.delete(attachment.file_path)
        await db.delete(attachment)
    await db.execute(sql_delete(ToolUsage).where(ToolUsage.quote_root_id == root_id))
    for version in family:
        await db.delete(version)
    await db.commit()


@router.post("/quotes/{quote_id}/respond", response_model=QuoteResponse)
async def record_quote_response(
    quote_id: uuid.UUID,
    request: PublicQuoteRespondRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record a customer decision received outside the share link (e.g. the
    PDF was downloaded and forwarded, and the customer agreed by phone or
    email). Unlike the public endpoint, expiry does not block this: the owner
    is recording what actually happened.
    """
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    if quote.status in (QuoteStatus.ACCEPTED, QuoteStatus.DECLINED):
        raise HTTPException(status_code=409, detail="This quote already has a response")

    if not await record_customer_response(db, quote.id, request.action, request.note):
        await db.rollback()
        raise HTTPException(status_code=409, detail="This quote already has a response")
    await db.commit()

    quote = await get_quote(db, current_user.id, quote.id)
    return _quote_to_response(quote)


# ---------------------------------------------------------------------------
# Versions & validity
# ---------------------------------------------------------------------------

@router.get("/quotes/{quote_id}/versions", response_model=List[QuoteVersionItem])
async def list_quote_versions(
    quote_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Every version in this quote's family, oldest first."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    rows = (await db.execute(
        select(Quote)
        .where(Quote.user_id == current_user.id, family_filter(family_root_id(quote)))
        .order_by(Quote.version)
    )).scalars().all()
    return [
        QuoteVersionItem(
            id=q.id, quote_number=q.quote_number, version=q.version or 1,
            status=_effective_quote_status(q).value, total_price=q.total_price,
            created_at=q.created_at, superseded_at=q.superseded_at,
            customer_viewed_at=q.customer_viewed_at, responded_at=q.responded_at,
        )
        for q in rows
    ]


@router.post("/quotes/{quote_id}/extend", response_model=QuoteResponse)
async def extend_quote_validity(
    quote_id: uuid.UUID,
    request: QuoteExtendValidityRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Push the validity date out by N days (from today if already lapsed)."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    if quote.superseded_at is not None:
        raise HTTPException(status_code=400, detail="Extend the latest version of this quote")
    if quote.status in (QuoteStatus.ACCEPTED, QuoteStatus.DECLINED):
        raise HTTPException(status_code=409, detail="This quote already has a customer response")
    start = max(quote.valid_until or datetime.utcnow(), datetime.utcnow())
    quote.valid_until = start + timedelta(days=request.days)
    if quote.status == QuoteStatus.EXPIRED:
        quote.status = QuoteStatus.SENT if quote.share_token else QuoteStatus.GENERATED
    await db.commit()
    quote = await get_quote(db, current_user.id, quote_id)
    return _quote_to_response(quote)


@router.patch("/quotes/{quote_id}/title", response_model=QuoteResponse)
async def rename_quote(
    quote_id: uuid.UUID,
    request: QuoteRenameRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rename a quote. The name belongs to the quote, so every version gets it."""
    quote = await get_quote(db, current_user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    family = (await db.execute(
        select(Quote).where(Quote.user_id == current_user.id, family_filter(family_root_id(quote)))
    )).scalars().all()
    for member in family:
        member.title = request.title
    await db.commit()
    quote = await get_quote(db, current_user.id, quote_id)
    return _quote_to_response(quote)


# ---------------------------------------------------------------------------
# Templates (saved quote defaults; payload is whatever the builder stores)
# ---------------------------------------------------------------------------

_TEMPLATE_PAYLOAD_LIMIT = 20_000  # bytes of JSON


def _check_template_payload(payload: dict) -> None:
    import json

    if len(json.dumps(payload, default=str)) > _TEMPLATE_PAYLOAD_LIMIT:
        raise HTTPException(status_code=413, detail="Template is too large")


@router.get("/quote-templates", response_model=List[QuoteTemplateResponse])
async def list_quote_templates(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = await db.execute(
        select(QuoteTemplate).where(QuoteTemplate.user_id == current_user.id).order_by(QuoteTemplate.name)
    )
    return list(rows.scalars().all())


@router.post("/quote-templates", response_model=QuoteTemplateResponse, status_code=201)
async def create_quote_template(
    request: QuoteTemplateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _check_template_payload(request.payload)
    count = (await db.execute(
        select(QuoteTemplate.id).where(QuoteTemplate.user_id == current_user.id)
    )).scalars().all()
    if len(count) >= 50:
        raise HTTPException(status_code=400, detail="You can keep up to 50 templates")
    template = QuoteTemplate(user_id=current_user.id, name=request.name.strip(), payload=request.payload)
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return template


async def _owned_template(db: AsyncSession, template_id: uuid.UUID, user: User) -> QuoteTemplate:
    template = await db.get(QuoteTemplate, template_id)
    if template is None or template.user_id != user.id:
        raise HTTPException(status_code=404, detail="Template not found")
    return template


@router.put("/quote-templates/{template_id}", response_model=QuoteTemplateResponse)
async def update_quote_template(
    template_id: uuid.UUID,
    request: QuoteTemplateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    template = await _owned_template(db, template_id, current_user)
    _check_template_payload(request.payload)
    template.name = request.name.strip()
    template.payload = request.payload
    await db.commit()
    await db.refresh(template)
    return template


@router.delete("/quote-templates/{template_id}", status_code=204)
async def delete_quote_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    template = await _owned_template(db, template_id, current_user)
    await db.delete(template)
    await db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Drawings / attachments (shared by every version of a quote)
# ---------------------------------------------------------------------------

ATTACHMENT_MAX_BYTES = 20 * 1024 * 1024
# Extension -> (content type, magic-byte prefixes). SVG and HTML are refused:
# both can carry script.
ATTACHMENT_TYPES = {
    ".pdf": ("application/pdf", (b"%PDF",)),
    ".png": ("image/png", (b"\x89PNG",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".webp": ("image/webp", (b"RIFF",)),
}


async def _owned_quote_root(db: AsyncSession, quote_id: uuid.UUID, user: User) -> uuid.UUID:
    quote = await get_quote(db, user.id, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    return family_root_id(quote)


async def _owned_attachment(db: AsyncSession, quote_id: uuid.UUID, attachment_id: uuid.UUID, user: User) -> QuoteAttachment:
    root_id = await _owned_quote_root(db, quote_id, user)
    attachment = await db.get(QuoteAttachment, attachment_id)
    if attachment is None or attachment.user_id != user.id or attachment.quote_root_id != root_id:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return attachment


@router.get("/quotes/{quote_id}/attachments", response_model=List[QuoteAttachmentResponse])
async def list_quote_attachments(
    quote_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    root_id = await _owned_quote_root(db, quote_id, current_user)
    rows = await db.execute(
        select(QuoteAttachment)
        .where(QuoteAttachment.user_id == current_user.id, QuoteAttachment.quote_root_id == root_id)
        .order_by(QuoteAttachment.created_at)
    )
    return list(rows.scalars().all())


@router.post("/quotes/{quote_id}/attachments", response_model=QuoteAttachmentResponse, status_code=201)
async def upload_quote_attachment(
    quote_id: uuid.UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Attach a 2D drawing (PDF or image) to the quote. Private by default."""
    import os

    root_id = await _owned_quote_root(db, quote_id, current_user)
    filename = os.path.basename(file.filename or "drawing")[:255]
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ATTACHMENT_TYPES:
        raise HTTPException(status_code=400, detail="Attach a PDF, PNG, JPG or WebP file")
    content = await file.read(ATTACHMENT_MAX_BYTES + 1)
    if len(content) > ATTACHMENT_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Drawings can be up to 20 MB")
    if not content:
        raise HTTPException(status_code=400, detail="The file is empty")
    content_type, magics = ATTACHMENT_TYPES[ext]
    if not any(content.startswith(m) for m in magics):
        raise HTTPException(status_code=400, detail="The file content doesn't match its extension")

    from app.services.antivirus import assert_clean

    await assert_clean(content, filename=filename)

    existing = (await db.execute(
        select(QuoteAttachment.id).where(QuoteAttachment.quote_root_id == root_id)
    )).scalars().all()
    if len(existing) >= 20:
        raise HTTPException(status_code=400, detail="A quote can have up to 20 attachments")

    stored = await storage.save(content, f"attachments/{current_user.id}/{uuid.uuid4().hex}{ext}")
    attachment = QuoteAttachment(
        user_id=current_user.id, quote_root_id=root_id, original_filename=filename,
        file_path=stored, content_type=content_type, file_size=len(content),
    )
    db.add(attachment)
    await db.commit()
    await db.refresh(attachment)
    return attachment


@router.patch("/quotes/{quote_id}/attachments/{attachment_id}", response_model=QuoteAttachmentResponse)
async def update_quote_attachment(
    quote_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: QuoteAttachmentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    attachment = await _owned_attachment(db, quote_id, attachment_id, current_user)
    attachment.share_with_customer = request.share_with_customer
    await db.commit()
    await db.refresh(attachment)
    return attachment


@router.get("/quotes/{quote_id}/attachments/{attachment_id}/download")
async def download_quote_attachment(
    quote_id: uuid.UUID,
    attachment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    attachment = await _owned_attachment(db, quote_id, attachment_id, current_user)
    return attachment_response(attachment, await storage.get(attachment.file_path))


@router.delete("/quotes/{quote_id}/attachments/{attachment_id}", status_code=204)
async def delete_quote_attachment(
    quote_id: uuid.UUID,
    attachment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    attachment = await _owned_attachment(db, quote_id, attachment_id, current_user)
    await storage.delete(attachment.file_path)
    await db.delete(attachment)
    await db.commit()
    return Response(status_code=204)


def attachment_response(attachment: QuoteAttachment, content: bytes) -> Response:
    """Serve an uploaded drawing as a download (never rendered inline: it is
    user-supplied content on our origin)."""
    from app.services.upload import content_disposition

    return Response(
        content=content,
        media_type=attachment.content_type,
        headers={
            # The shared helper ASCII-folds the plain filename=; interpolating
            # the raw name made Starlette's Latin-1 header encoding raise (500)
            # for names such as "图纸.pdf" or ones containing an en dash.
            "Content-Disposition": content_disposition("attachment", attachment.original_filename),
            "X-Content-Type-Options": "nosniff",
        },
    )


def _quote_to_response(quote: Quote) -> QuoteResponse:
    """Convert Quote model to response schema."""
    matched_vendor = None
    if quote.matched_vendor:
        score = 0.0
        details = quote.vendor_match_details or {}
        selected = details.get("selected") if isinstance(details, dict) else None
        if isinstance(selected, dict):
            score = float((selected.get("score") or {}).get("total", 0.0))
        matched_vendor = VendorMatchSummary(
            vendor_id=quote.matched_vendor.id,
            vendor_name=quote.matched_vendor.name,
            score=score,
            details=details,
        )

    return QuoteResponse(
        id=quote.id,
        quote_number=quote.quote_number,
        title=quote.title,
        version=quote.version or 1,
        root_quote_id=quote.root_quote_id,
        superseded_at=quote.superseded_at,
        customer_viewed_at=quote.customer_viewed_at,
        line_items=quote.line_items,
        engine_total=quote.engine_total,
        customer_id=quote.customer_id,
        customer_name=quote.customer_name,
        customer_email=quote.customer_email,
        customer_company=quote.customer_company,
        rfq_number=quote.rfq_number,
        part_name=quote.part_name,
        part_number=quote.part_number,
        revision=quote.revision,
        rfq_date=quote.rfq_date,
        quote_due_date=quote.quote_due_date,
        annual_volume=quote.annual_volume,
        batch_size=quote.batch_size,
        target_price=quote.target_price,
        application=quote.application,
        raw_form=quote.raw_form,
        raw_size=quote.raw_size,
        net_weight_kg=quote.net_weight_kg,
        raw_weight_kg=quote.raw_weight_kg,
        buy_to_fly_ratio=quote.buy_to_fly_ratio,
        requested_surface_finish=quote.requested_surface_finish,
        tolerance_notes=quote.tolerance_notes,
        hsn_code=quote.hsn_code,
        complexity_level=quote.complexity_level,
        process_routing=quote.process_routing,
        matched_vendor=matched_vendor,
        vendor_match_details=quote.vendor_match_details,
        cad_file=CADFileResponse(
            id=quote.cad_file.id,
            original_filename=quote.cad_file.original_filename,
            file_format=quote.cad_file.file_format,
            file_size=quote.cad_file.file_size,
            file_hash=quote.cad_file.file_hash,
            processing_status=quote.cad_file.processing_status.value,
            processing_error=quote.cad_file.processing_error,
            created_at=quote.cad_file.created_at,
            processed_at=quote.cad_file.processed_at,
        ),
        material=MaterialResponse.model_validate(quote.material),
        surface_finish=SurfaceFinishResponse.model_validate(quote.surface_finish),
        inspection_level=InspectionLevelResponse.model_validate(quote.inspection_level),
        quantity=quote.quantity,
        material_cost=quote.material_cost,
        machining_cost=quote.machining_cost,
        finish_cost=quote.finish_cost,
        inspection_cost=quote.inspection_cost,
        subtotal=quote.subtotal,
        margin_factor=quote.margin_factor,
        total_price=quote.total_price,
        unit_price=quote.unit_price,
        estimated_lead_time_days=quote.estimated_lead_time_days,
        status=_effective_quote_status(quote).value,
        valid_until=quote.valid_until,
        share_token=quote.share_token,
        predicted_costing=quote.predicted_costing,
        actual_costing=quote.actual_costing,
        responded_at=quote.responded_at,
        customer_response_note=quote.customer_response_note,
        pdf_path=quote.pdf_path,
        price_validity=quote.price_validity,
        gst=quote.gst,
        delivery=quote.delivery,
        payment_terms=quote.payment_terms,
        incoterms=quote.incoterms,
        tooling_ownership=quote.tooling_ownership,
        packaging=quote.packaging,
        terms_and_conditions=quote.terms_and_conditions,
        dfm_exceptions=quote.dfm_exceptions,
        notes=quote.notes,
        created_at=quote.created_at,
        updated_at=quote.updated_at,
    )
