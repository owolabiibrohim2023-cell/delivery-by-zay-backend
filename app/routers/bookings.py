"""Bookings routes."""

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.booking import Booking
from app.routers.auth import get_current_user, require_admin
from app.schemas.booking import BookingCreate, BookingRead
from app.services.email_service import send_templated
from app.utils.format_refs import generate_reference

router = APIRouter(prefix="/bookings", tags=["bookings"])


@router.post("", response_model=BookingRead, status_code=201)
def create_booking(payload: BookingCreate, db: Session = Depends(get_db)):
    """Public: submit a booking request (pending administrator review)."""
    booking = Booking(
        reference=generate_reference("D3Z"),
        sender_name=payload.sender.full_name,
        sender_email=payload.sender.email.lower(),
        sender_phone=payload.sender.phone,
        sender_address=payload.sender.pickup_address,
        sender_state=payload.sender.state,
        sender_country=payload.sender.country,
        receiver_name=payload.receiver.full_name,
        receiver_email=payload.receiver.email,
        receiver_phone=payload.receiver.phone,
        receiver_address=payload.receiver.address,
        receiver_city=payload.receiver.city,
        receiver_state=payload.receiver.state,
        receiver_country=payload.receiver.country,
        receiver_postal_code=payload.receiver.postal_code,
        package_json=json.dumps(payload.pkg.model_dump(), ensure_ascii=False),
        tracking_mode=(payload.tracking_mode if payload.tracking_mode in ("in_transit", "courier") else "in_transit"),
        status="Pending Review",
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)

    send_templated(
        "booking_confirmation",
        booking.sender_email,
        {"name": booking.sender_name, "message": f"Your booking {booking.reference} has been received and is under review."},
    )
    return booking


@router.get("/mine", response_model=list[BookingRead])
def my_bookings(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return list(
        db.scalars(
            select(Booking)
            .where(Booking.sender_email == user.email)
            .order_by(Booking.created_at.desc())
        )
    )


@router.get("", response_model=list[BookingRead])
def all_bookings(db: Session = Depends(get_db), admin=Depends(require_admin)):
    return list(db.scalars(select(Booking).order_by(Booking.created_at.desc())))


@router.post("/${booking_id}/status", response_model=BookingRead)
def set_status(booking_id: int, payload: dict, db: Session = Depends(get_db), admin=Depends(require_admin)):
    booking = db.get(Booking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found.")
    status = payload.get("status")
    if status not in ("Approved", "Rejected", "Pending Review"):
        raise HTTPException(status_code=422, detail="Invalid status.")
    booking.status = status
    if status == "Rejected":
        booking.rejection_reason = payload.get("rejection_reason")
    db.commit()
    db.refresh(booking)

    send_templated(
        "booking_approval" if status == "Approved" else "quotation_response",
        booking.sender_email,
        {"name": booking.sender_name, "message": f"Booking {booking.reference} status: {status}"},
    )
    return booking
