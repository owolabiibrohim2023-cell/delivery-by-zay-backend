"""Admin API — the endpoints the DBZ admin dashboard consumes.

All routes here are protected by require_admin (backend-enforced RBAC).
Backward-compatible aliases are provided because the dashboard's service
layer already targets these exact paths:
  GET  /api/admin/shipments                     (search q, status, page, limit)
  POST /api/admin/shipments                     (trusted create + first event)
  POST /api/admin/shipments/{id}/tracking       (status change + history)
  GET  /api/admin/bookings                      (alias of GET /api/bookings)
  POST /api/admin/bookings/{id}/status          (alias)
  GET  /api/admin/quotes                        (alias of GET /api/quotes)
  POST /api/admin/quotes/{id}/respond           (alias)
  POST /api/admin/notifications                 (alias of POST /api/notifications)
  GET  /api/admin/customers                     (search q, page, limit)
  GET  /api/admin/stats                         (dashboard statistics)

Lists return plain arrays (the dashboard currently consumes arrays);
search/filter/pagination are applied server-side via query parameters.
"""

from datetime import date
from math import ceil

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.booking import Booking
from app.models.notification import Notification
from app.models.payment import Payment
from app.models.quotation import Quotation
from app.models.shipment import STATUSES, Shipment
from app.models.tracking_event import TrackingEvent
from app.models.user import User
from app.routers.auth import require_admin
from app.schemas.shipment import AdminShipmentCreate
from app.services import tracking_service
from app.services.email_service import send_templated
from app.utils.audit import write_audit
from app.utils.format_refs import generate_reference

router = APIRouter(prefix="/admin", tags=["admin"])


# ----------------------------------------------------------------- helpers


def _shipment_public(shipment: Shipment) -> dict:
    """CamelCase payload consumed by the dashboard tables."""
    return {
        "id": shipment.id,
        "trackingNumber": shipment.tracking_number,
        "customerEmail": shipment.customer_email,
        "origin": {
            "city": shipment.origin_city,
            "state": shipment.origin_state,
            "country": shipment.origin_country,
        },
        "destination": {
            "city": shipment.dest_city,
            "state": shipment.dest_state,
            "country": shipment.dest_country,
        },
        "method": shipment.method,
        "service": shipment.service,
        "weight": float(shipment.weight_kg) if shipment.weight_kg else None,
        "pieces": shipment.pieces,
        "description": shipment.description,
        "status": shipment.status,
        "carrier": shipment.carrier,
        "shipDate": shipment.ship_date.isoformat() if shipment.ship_date else None,
        "estimatedDelivery": (
            shipment.estimated_delivery.isoformat() if shipment.estimated_delivery else None
        ),
        "paid": bool(shipment.paid),
        "trackingMode": shipment.tracking_mode or "in_transit",
        "createdAt": shipment.created_at.isoformat() if shipment.created_at else None,
        "history": [
            {
                "status": e.status,
                "previousStatus": e.previous_status,
                "location": e.location,
                "note": e.note,
                "timestamp": e.event_time.isoformat() if e.event_time else None,
            }
            for e in shipment.tracking_events
        ],
    }


def _booking_public(booking: Booking) -> dict:
    pkg = booking.package()
    return {
        "id": booking.id,
        "reference": booking.reference,
        "status": booking.status,
        "trackingMode": booking.tracking_mode or "in_transit",
        "shipmentId": booking.shipment_id,
        "createdAt": booking.created_at.isoformat() if booking.created_at else None,
        "sender": {
            "fullName": booking.sender_name,
            "email": booking.sender_email,
            "phone": booking.sender_phone,
            "pickupAddress": booking.sender_address,
            "state": booking.sender_state,
            "country": booking.sender_country,
        },
        "receiver": {
            "fullName": booking.receiver_name,
            "email": booking.receiver_email,
            "phone": booking.receiver_phone,
            "address": booking.receiver_address,
            "city": booking.receiver_city,
            "state": booking.receiver_state,
            "country": booking.receiver_country,
            "postalCode": booking.receiver_postal_code,
        },
        "pkg": pkg,
        "rejectionReason": booking.rejection_reason,
    }


def _quote_public(quote: Quotation) -> dict:
    return {
        "id": quote.id,
        "reference": quote.reference,
        "name": quote.name,
        "email": quote.email,
        "phone": quote.phone,
        "origin": quote.origin,
        "destination": quote.destination,
        "packageType": quote.package_type,
        "weight": quote.weight_kg,
        "dimensions": quote.dimensions,
        "preference": quote.shipping_preference,
        "notes": quote.notes,
        "status": quote.status,
        "response": quote.response,
        "createdAt": quote.created_at.isoformat() if quote.created_at else None,
    }


def _page_params(page: int, limit: int) -> tuple[int, int]:
    limit = max(1, min(limit, 200))
    page = max(1, page)
    return page, limit


# --------------------------------------------------------------- shipments


@router.get("/shipments")
def admin_list_shipments(
    q: str | None = Query(default=None, description="Search tracking number, customer email, destination"),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Admin shipment list with search, status filter and pagination."""
    stmt = select(Shipment).options(joinedload(Shipment.tracking_events))

    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Shipment.tracking_number.ilike(needle),
                Shipment.customer_email.ilike(needle),
                Shipment.dest_city.ilike(needle),
                Shipment.dest_country.ilike(needle),
            )
        )
    if status:
        stmt = stmt.where(Shipment.status == status)

    stmt = stmt.order_by(Shipment.id.desc())
    rows = db.scalars(stmt).unique().all()

    if page > 1 or limit:
        page, limit = _page_params(page, limit)
        start = (page - 1) * limit
        rows = rows[start : start + limit]

    return [_shipment_public(s) for s in rows]


@router.post("/shipments")
def admin_create_shipment(
    payload: AdminShipmentCreate,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Admin creates a shipment with trusted server-side data.

    A unique tracking number is generated unless a unique one is supplied.
    The first tracking event and an audit entry are written immediately.
    NOTE: charges/invoices are created separately via POST /api/payments —
    amounts are never accepted from the client.
    """
    if payload.status not in STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status.")

    tracking_number = (payload.tracking_number or "").strip().upper()
    if tracking_number:
        exists = db.scalar(select(Shipment).where(Shipment.tracking_number == tracking_number))
        if exists:
            raise HTTPException(status_code=409, detail="That tracking number already exists.")
    else:
        tracking_number = generate_reference("D3Z")

    origin = payload.origin or {}
    destination = payload.destination or {}

    shipment = Shipment(
        tracking_number=tracking_number,
        customer_email=payload.customer_email.strip().lower(),
        origin_city=(origin.get("city") or "—")[:120],
        origin_state=(origin.get("state") or None),
        origin_country=(origin.get("country") or "Nigeria")[:120],
        dest_city=(destination.get("city") or "—")[:120],
        dest_state=(destination.get("state") or None),
        dest_country=(destination.get("country") or "—")[:120],
        method=payload.method,
        service=payload.service,
        weight_kg=payload.weight,
        pieces=payload.pieces,
        description=payload.description,
        carrier=payload.carrier,
        ship_date=payload.ship_date,
        estimated_delivery=payload.estimated_delivery,
        internal_notes=payload.notes,
        status="Booking Received",
    )
    db.add(shipment)
    db.flush()

    tracking_service.record_status_change(
        db,
        shipment,
        new_status="Booking Received",
        actor_email=admin.email,
        actor_role="admin",
        location=f"{shipment.origin_city}, Nigeria",
        note="Shipment created by admin — booking received.",
        action="shipment.create",
    )
    db.commit()
    db.refresh(shipment)
    return _shipment_public(shipment)


@router.patch("/shipments/{shipment_id}")
def admin_update_shipment(
    shipment_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Edit shipment details (destination, weight, carrier, ETA, notes).
    Status changes go through the tracking endpoints so history stays
    append-only — this endpoint never touches `status` or `paid`."""
    shipment = db.scalar(
        select(Shipment).options(joinedload(Shipment.tracking_events)).where(Shipment.id == shipment_id)
    )
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found.")

    editable = {
        "dest_city": "dest_city",
        "dest_state": "dest_state",
        "dest_country": "dest_country",
        "weight_kg": "weight",
        "pieces": "pieces",
        "description": "description",
        "carrier": "carrier",
        "estimated_delivery": "estimated_delivery",
        "internal_notes": "notes",
        "method": "method",
        "service": "service",
    }
    changed = []
    for field, key in editable.items():
        if key in payload and payload[key] is not None:
            current = getattr(shipment, field)
            new = payload[key]
            if field in ("weight_kg",):
                new = float(new)
            elif field == "pieces":
                new = int(new)
            if current != new:
                setattr(shipment, field, new)
                changed.append(field)

    if not changed:
        return _shipment_public(shipment)

    write_audit(
        db,
        actor_email=admin.email,
        actor_role="admin",
        action="shipment.edit",
        entity_type="shipment",
        entity_id=str(shipment.id),
        detail="updated: " + ", ".join(changed),
    )
    db.commit()
    db.refresh(shipment)
    return _shipment_public(shipment)


@router.post("/shipments/{shipment_id}/tracking")
def admin_shipment_tracking(
    shipment_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Alias of POST /api/shipments/{id}/tracking for the dashboard."""
    from app.schemas.shipment import TrackingUpdate

    shipment = db.scalar(
        select(Shipment).options(joinedload(Shipment.tracking_events)).where(Shipment.id == shipment_id)
    )
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found.")
    if not shipment.paid:
        raise HTTPException(
            status_code=402,
            detail="Payment is not verified yet — tracking updates unlock after payment succeeds.",
        )

    parsed = TrackingUpdate(**payload)
    if parsed.status not in STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status.")

    tracking_service.record_status_change(
        db,
        shipment,
        new_status=parsed.status,
        actor_email=admin.email,
        actor_role="admin",
        location=parsed.location,
        note=parsed.note,
        estimated_delivery=parsed.estimated_delivery,
        carrier=parsed.carrier,
    )
    db.commit()
    db.refresh(shipment)
    return _shipment_public(shipment)


# ---------------------------------------------------------------- bookings


@router.get("/bookings")
def admin_list_bookings(
    q: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Admin booking list with search, status filter and pagination."""
    stmt = select(Booking)
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(Booking.reference.ilike(needle), Booking.sender_email.ilike(needle), Booking.sender_name.ilike(needle)))
    if status:
        stmt = stmt.where(Booking.status == status)
    rows = db.scalars(stmt.order_by(Booking.id.desc())).all()

    page, limit = _page_params(page, limit)
    start = (page - 1) * limit
    return [_booking_public(b) for b in rows[start : start + limit]]


@router.post("/bookings/{booking_id}/status")
def admin_booking_status(
    booking_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Alias of POST /api/bookings/{id}/status — approves/rejects a booking."""
    booking = db.get(Booking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found.")
    status = payload.get("status")
    if status not in ("Approved", "Rejected", "Pending Review"):
        raise HTTPException(status_code=422, detail="Invalid status.")

    previous = booking.status
    booking.status = status
    if status == "Rejected":
        booking.rejection_reason = payload.get("rejection_reason")
    write_audit(
        db,
        actor_email=admin.email,
        actor_role="admin",
        action=f"booking.{status.lower().replace(' ', '_')}",
        entity_type="booking",
        entity_id=str(booking.id),
        detail=f"{previous} → {status}" + (f" — {booking.rejection_reason}" if booking.rejection_reason else ""),
    )
    db.commit()
    db.refresh(booking)

    send_templated(
        "booking_approval" if status == "Approved" else "quotation_response",
        booking.sender_email,
        {"name": booking.sender_name, "message": f"Booking {booking.reference} status: {status}"},
    )
    return _booking_public(booking)


# ------------------------------------------------------------------ quotes


@router.get("/quotes")
def admin_list_quotes(
    q: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Admin quotation list with search, status filter and pagination."""
    stmt = select(Quotation)
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(Quotation.reference.ilike(needle), Quotation.email.ilike(needle), Quotation.name.ilike(needle)))
    if status:
        stmt = stmt.where(Quotation.status == status)
    rows = db.scalars(stmt.order_by(Quotation.id.desc())).all()

    page, limit = _page_params(page, limit)
    start = (page - 1) * limit
    return [_quote_public(qt) for qt in rows[start : start + limit]]


@router.post("/quotes/{quote_id}/respond")
def admin_quote_respond(
    quote_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Alias of POST /api/quotes/{id}/respond."""
    from app.routers.quotations import respond as quotes_respond

    return quotes_respond(
        quote_id=quote_id,
        payload=payload,
        db=db,
        admin=admin,
    )


# ---------------------------------------------------------- notifications


@router.post("/notifications", status_code=201)
def admin_send_notification(payload: dict, db: Session = Depends(get_db), admin=Depends(require_admin)):
    """Alias of POST /api/notifications (admin broadcast)."""
    from app.routers.notifications import send_notification
    from app.schemas.notification import NotificationSend

    return send_notification(payload=NotificationSend(**payload), db=db, admin=admin)


# ---------------------------------------------------------------- customers


@router.get("/customers")
def admin_list_customers(
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Registered customer accounts with profile + shipment counts."""
    stmt = select(User).where(User.role == "customer")
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(needle), User.email.ilike(needle)))

    users = db.scalars(stmt.order_by(User.id.desc())).all()
    page, limit = _page_params(page, limit)
    start = (page - 1) * limit
    window = users[start : start + limit]

    out = []
    for u in window:
        shipment_count = db.scalar(
            select(func.count(Shipment.id)).where(Shipment.customer_email == u.email)
        )
        out.append(
            {
                "id": u.id,
                "name": u.full_name,
                "email": u.email,
                "phone": u.phone,
                "role": u.role,
                "joined": u.created_at.isoformat() if u.created_at else None,
                "shipments": int(shipment_count or 0),
            }
        )
    return out


# ------------------------------------------------------------------- stats


@router.get("/stats")
def admin_stats(db: Session = Depends(get_db), admin=Depends(require_admin)):
    """Dashboard statistics — computed server-side from real records."""
    def count(model, *filters):
        stmt = select(func.count(model.id))
        for f in filters:
            stmt = stmt.where(f)
        return int(db.scalar(stmt) or 0)

    customers = count(User, User.role == "customer")
    shipments_total = count(Shipment)
    shipments_active = count(
        Shipment,
        Shipment.status.in_(["Booking Received", "Payment Pending", "Payment Confirmed", "Processing", "Shipment Received", "In Transit", "Customs Clearance", "Out for Delivery", "On Hold"]),
    )
    shipments_delivered = count(Shipment, Shipment.status == "Delivered")
    bookings_pending = count(Booking, Booking.status == "Pending Review")
    bookings_approved = count(Booking, Booking.status == "Approved")
    quotes_new = count(Quotation, Quotation.status == "New")
    payments_successful = count(Payment, Payment.status == "Successful")
    payments_pending = count(Payment, Payment.status == "Pending")
    amount_successful = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status == "Successful")
    )

    return {
        "customers": customers,
        "shipments": {
            "total": shipments_total,
            "active": shipments_active,
            "delivered": shipments_delivered,
        },
        "bookings": {"pending": bookings_pending, "approved": bookings_approved},
        "quotes": {"new": quotes_new},
        "payments": {
            "successful": payments_successful,
            "pending": payments_pending,
            "amountSuccessful": float(amount_successful or 0),
        },
    }
