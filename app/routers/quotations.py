"""Quotations routes."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.quotation import Quotation
from app.routers.auth import get_current_user, require_admin
from app.schemas.quotation import QuotationCreate, QuotationRead
from app.services.email_service import send_templated
from app.utils.audit import write_audit
from app.utils.format_refs import generate_reference

router = APIRouter(prefix="/quotes", tags=["quotes"])


@router.post("", response_model=QuotationRead, status_code=201)
def create_quotation(payload: QuotationCreate, db: Session = Depends(get_db)):
    quotation = Quotation(
        reference=generate_reference("QTE"),
        name=payload.name,
        email=payload.email.lower(),
        phone=payload.phone,
        origin=payload.origin,
        destination=payload.destination,
        package_type=payload.packageType,
        weight_kg=payload.weight,
        dimensions=payload.dimensions,
        shipping_preference=payload.preference,
        notes=payload.notes,
        status="New",
    )
    db.add(quotation)
    db.commit()
    db.refresh(quotation)
    return quotation


@router.get("/mine", response_model=list[QuotationRead])
def my_quotes(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return list(
        db.scalars(select(Quotation).where(Quotation.email == user.email).order_by(Quotation.created_at.desc()))
    )


@router.get("", response_model=list[QuotationRead])
def all_quotes(db: Session = Depends(get_db), admin=Depends(require_admin)):
    return list(db.scalars(select(Quotation).order_by(Quotation.created_at.desc())))


@router.post("/{quote_id}/respond", response_model=QuotationRead)
def respond(quote_id: int, payload: dict, db: Session = Depends(get_db), admin=Depends(require_admin)):
    quote = db.get(Quotation, quote_id)
    if not quote:
        raise HTTPException(status_code=404, detail="Quotation not found.")
    quote.response = payload.get("message")
    quote.status = "Responded"
    quote.responded_by = admin.email
    write_audit(
        db,
        actor_email=admin.email,
        actor_role="admin",
        action="quote.respond",
        entity_type="quotation",
        entity_id=str(quote.id),
        detail=(payload.get("message") or "")[:200],
    )
    db.commit()
    db.refresh(quote)

    send_templated(
        "quotation_response",
        quote.email,
        {"name": quote.name, "message": quote.response or ""},
    )
    return quote
