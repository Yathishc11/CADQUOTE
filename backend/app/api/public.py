"""Public (unauthenticated) endpoints for customer-facing quote pages.

A quote becomes publicly reachable only after its owner generates a share
token; the token is an unguessable capability URL. Internal cost breakdowns
and margins are never exposed here.
"""
import re
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core import ratelimit
from app.core.database import get_db
from app.core.errors import internal_error
from app.core.security_log import log_security_event
from app.models.models import Quote, QuoteAttachment, QuoteStatus
from app.schemas.schemas import (
    PublicQuoteAdjustment,
    PublicQuoteAttachment,
    PublicQuoteLineItem,
    PublicQuoteRespondRequest,
    PublicQuoteResponse,
    PublicSellerInfo,
)
from app.services.document import ensure_quote_document, pdf_generator
from app.services.quote import family_root_id, record_customer_response
from app.services.storage import storage

router = APIRouter(tags=["Public Quotes"], prefix="/public")


# A share token is a bearer capability: 24 random bytes, so guessing is not
# feasible, but the attempt rate is still capped so the endpoint cannot be
# used as an oracle or a resource-exhaustion lever.
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _validate_share_token(share_token: str) -> str:
    token = share_token.strip()
    if not _TOKEN_PATTERN.fullmatch(token):
        raise HTTPException(status_code=404, detail="Quote not found")
    return token


async def _get_shared_quote(db: AsyncSession, share_token: str) -> Quote:
    share_token = _validate_share_token(share_token)
    query = (
        select(Quote)
        .where(Quote.share_token == share_token)
        .options(
            selectinload(Quote.user),
            selectinload(Quote.material),
            selectinload(Quote.surface_finish),
            selectinload(Quote.inspection_level),
            selectinload(Quote.cad_file),
        )
    )
    result = await db.execute(query)
    quote = result.scalar_one_or_none()
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    return quote


def _public_status(quote: Quote) -> str:
    """Customer-visible status; validity lapses only matter for open quotes."""
    if quote.status in (QuoteStatus.ACCEPTED, QuoteStatus.DECLINED, QuoteStatus.EXPIRED):
        return quote.status.value
    if quote.valid_until is not None and quote.valid_until < datetime.utcnow():
        return QuoteStatus.EXPIRED.value
    return quote.status.value


def _public_line_items(quote: Quote) -> list[PublicQuoteLineItem]:
    combined = pdf_generator._parse_combined_items(quote.notes)
    if combined:
        items = []
        for item in combined:
            quantity = max(int(item["quantity"]), 1)
            line_total = Decimal(str(item["line_total"]))
            items.append(
                PublicQuoteLineItem(
                    part_name=item["file_name"],
                    quantity=quantity,
                    unit_price=line_total / quantity,
                    line_total=line_total,
                )
            )
        return items

    part_name = quote.part_name or (
        quote.cad_file.original_filename if quote.cad_file else "Machined part"
    )
    return [
        PublicQuoteLineItem(
            part_name=part_name,
            quantity=quote.quantity or 1,
            unit_price=quote.unit_price,
            line_total=quote.engine_total if quote.engine_total is not None else quote.total_price,
        )
    ]


async def _shared_attachments(db: AsyncSession, quote: Quote) -> list[QuoteAttachment]:
    rows = await db.execute(
        select(QuoteAttachment)
        .where(
            QuoteAttachment.quote_root_id == family_root_id(quote),
            QuoteAttachment.user_id == quote.user_id,
            QuoteAttachment.share_with_customer.is_(True),
        )
        .order_by(QuoteAttachment.created_at)
    )
    return list(rows.scalars().all())


def _to_public_response(quote: Quote, attachments: list[QuoteAttachment] | None = None) -> PublicQuoteResponse:
    return PublicQuoteResponse(
        quote_number=quote.quote_number,
        title=quote.title,
        status=_public_status(quote),
        customer_name=quote.customer_name,
        customer_company=quote.customer_company,
        part_name=quote.part_name,
        material_name=quote.material.name if quote.material else None,
        surface_finish_name=quote.surface_finish.name if quote.surface_finish else None,
        inspection_level_name=quote.inspection_level.name if quote.inspection_level else None,
        tolerance_notes=quote.tolerance_notes,
        line_items=_public_line_items(quote),
        adjustments=[PublicQuoteAdjustment(**item) for item in (quote.line_items or [])],
        attachments=[
            PublicQuoteAttachment(id=a.id, original_filename=a.original_filename, file_size=a.file_size)
            for a in (attachments or [])
        ],
        version=quote.version or 1,
        total_price=quote.total_price,
        estimated_lead_time_days=quote.estimated_lead_time_days,
        valid_until=quote.valid_until,
        created_at=quote.created_at,
        payment_terms=quote.payment_terms,
        delivery=quote.delivery,
        gst=quote.gst,
        price_validity=quote.price_validity,
        responded_at=quote.responded_at,
        customer_response_note=quote.customer_response_note,
        seller=PublicSellerInfo(
            company_name=quote.user.company_name if quote.user else "ForgeQuote",
            company_address=quote.user.company_address if quote.user else None,
            contact_name=quote.user.full_name if quote.user else None,
            email=quote.user.email if quote.user else None,
            phone=quote.user.phone_number if quote.user else None,
            brand_color=quote.user.brand_color if quote.user else None,
        ),
    )


@router.get("/quotes/{share_token}", response_model=PublicQuoteResponse)
async def get_public_quote(
    request: Request,
    share_token: str,
    db: AsyncSession = Depends(get_db),
):
    await ratelimit.enforce(request, "public.quote.view", limit=60, window_seconds=300)
    quote = await _get_shared_quote(db, share_token)
    # Lets the shop see "viewed by customer" on this version.
    now = datetime.utcnow()
    if quote.customer_viewed_at is None or now - quote.customer_viewed_at > timedelta(minutes=10):
        quote.customer_viewed_at = now
        await db.commit()
        await db.refresh(quote)
    return _to_public_response(quote, await _shared_attachments(db, quote))


@router.post("/quotes/{share_token}/respond", response_model=PublicQuoteResponse)
async def respond_to_public_quote(
    http_request: Request,
    share_token: str,
    request: PublicQuoteRespondRequest,
    db: AsyncSession = Depends(get_db),
):
    # Unauthenticated state change guarded by the capability token; keep the
    # attempt rate low so a leaked link cannot be hammered.
    await ratelimit.enforce(http_request, "public.quote.respond", limit=10, window_seconds=300)
    quote = await _get_shared_quote(db, share_token)

    status = _public_status(quote)
    if status == QuoteStatus.EXPIRED.value:
        raise HTTPException(status_code=409, detail="This quote has expired and can no longer be accepted")
    if status in (QuoteStatus.ACCEPTED.value, QuoteStatus.DECLINED.value):
        raise HTTPException(status_code=409, detail="This quote has already been responded to")

    recorded = await record_customer_response(
        db,
        quote.id,
        request.action,
        request.note,
        blocked_statuses=(QuoteStatus.ACCEPTED, QuoteStatus.DECLINED, QuoteStatus.EXPIRED),
    )
    if not recorded:
        await db.rollback()
        raise HTTPException(status_code=409, detail="This quote has already been responded to")
    await db.commit()
    await db.refresh(quote)

    log_security_event(
        "quote.public_response",
        request=http_request,
        user_id=quote.user_id,
        quote_id=str(quote.id),
        action=request.action,
    )
    return _to_public_response(quote, await _shared_attachments(db, quote))


@router.get("/quotes/{share_token}/pdf")
async def download_public_quote_pdf(
    request: Request,
    share_token: str,
    db: AsyncSession = Depends(get_db),
):
    await ratelimit.enforce(request, "public.quote.pdf", limit=20, window_seconds=300)
    quote = await _get_shared_quote(db, share_token)

    try:
        pdf_path = await ensure_quote_document(db, quote, issuer=quote.user)
    except Exception as e:
        raise internal_error(
            e, context="public quote PDF generation",
            public_message="We could not generate this quote PDF.",
        )

    return FileResponse(
        path=pdf_path,
        filename=f"{quote.quote_number}.pdf",
        media_type="application/pdf",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/quotes/{share_token}/attachments/{attachment_id}")
async def download_public_attachment(
    request: Request,
    share_token: str,
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
):
    """A drawing the shop shared on this quote; anything else is a 404."""
    import uuid

    from app.api.quotes import attachment_response

    await ratelimit.enforce(request, "public.quote.attachment", limit=30, window_seconds=300)
    quote = await _get_shared_quote(db, share_token)
    try:
        attachment_uuid = uuid.UUID(attachment_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Attachment not found")
    shared = {a.id: a for a in await _shared_attachments(db, quote)}
    attachment = shared.get(attachment_uuid)
    if attachment is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return attachment_response(attachment, await storage.get(attachment.file_path))
