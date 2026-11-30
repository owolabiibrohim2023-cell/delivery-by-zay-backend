"""Shipments & tracking routes.

Public tracking is PAYMENT-GATED: a shipment only exposes its tracking
history once its payment record has been verified Successful (server-side
via Paystack API verification or a signed webhook). Administrators also
cannot post tracking milestones until payment is confirmed.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.shipment import STATUSES, Shipment
from app.routers.auth import get_current_user, require_admin
from app.schemas.shipment import ShipmentRead, TrackingUpdate
from app.services import tracking_service

router = APIRouter(prefix="/shipments", tags=["shipments"])


def shipment_to_public(shipment: Shipment) -> dict:
    """CamelCase public shape used by the tracking pages (includes a
    `history` alias of the tracking events for the frontend timeline)."""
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
        "history": [
            {
                "status": e.status,
                "location": e.location,
                "note": e.note,
                "timestamp": e.event_time.isoformat() if e.event_time else None,
            }
            for e in shipment.tracking_events
        ],
    }


@router.get("/track/{tracking_number}")
def track(tracking_number: str, db: Session = Depends(get_db)):
    """Public tracking by tracking number — payment-gated.

    Returns 402 with code PAYMENT_PENDING while the shipment is unpaid:
    there is no active tracking process before payment is made.
    """
    shipment = db.scalar(
        select(Shipment)
        .options(joinedload(Shipment.tracking_events))
        .where(Shipment.tracking_number == tracking_number.strip().upper())
    )
    if not shipment:
        raise HTTPException(status_code=404, detail="No shipment found for this tracking number.")

    if not shipment.paid:
        raise HTTPException(
            status_code=402,
            detail=(
                "Payment pending — active tracking starts as soon as your payment is confirmed. "
                "Pay from your dashboard (Payments) or contact the DBZ team."
            ),
        )

    return shipment_to_public(shipment)


@router.get("/mine", response_model=list[ShipmentRead])
def my_shipments(db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Shipments belonging to the authenticated customer."""
    return list(
        db.scalars(
            select(Shipment)
            .options(joinedload(Shipment.tracking_events))
            .where(Shipment.customer_email == user.email)
            .order_by(Shipment.id.desc())
        ).unique()
    )


@router.get("/{shipment_id}", response_model=ShipmentRead)
def get_shipment(shipment_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Customers can only read their own shipments (server-side enforcement)."""
    shipment = db.scalar(
        select(Shipment)
        .options(joinedload(Shipment.tracking_events))
        .where(Shipment.id == shipment_id)
    )
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found.")
    if user.role != "admin" and shipment.customer_email != user.email:
        raise HTTPException(status_code=403, detail="You do not have access to this shipment.")
    return shipment


@router.post("/{shipment_id}/tracking", response_model=ShipmentRead)
def add_tracking_event(
    shipment_id: int,
    payload: TrackingUpdate,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Admin: add a tracking event, update status / ETA / carrier.

    Blocked until the shipment's payment is verified — no active tracking
    process may exist for an unpaid booking.
    """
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

    if payload.status not in STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status.")

    tracking_service.record_status_change(
        db,
        shipment,
        new_status=payload.status,
        actor_email=admin.email,
        actor_role="admin",
        location=payload.location,
        note=payload.note,
        estimated_delivery=payload.estimated_delivery,
        carrier=payload.carrier,
    )
    db.commit()
    db.refresh(shipment)
    return shipment


# Cancellation business rules (DBZ workflow):
#   • Customers may self-cancel only BEFORE the shipment has left DBZ custody
#     (Booking Received, Payment Pending, Payment Confirmed, Processing, On Hold)
#     and only while payment is NOT Successful — paid shipments are refunded
#     through support, so an administrator handles those.
#   • Delivered and Cancelled shipments can never be cancelled again.
CUSTOMER_CANCELLABLE = {"Booking Received", "Payment Pending", "Payment Confirmed", "Processing", "On Hold"}


@router.post("/{shipment_id}/cancel", response_model=ShipmentRead)
def cancel_shipment(
    shipment_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """Cancel a shipment (customer-owned or admin).

    Body: {"reason": "..."} (optional). Enforces the cancellation rules above;
    admins may cancel any not-Delivered/Cancelled shipment.
    """
    shipment = db.scalar(
        select(Shipment).options(joinedload(Shipment.tracking_events)).where(Shipment.id == shipment_id)
    )
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found.")

    is_admin = user.role == "admin"
    if not is_admin and shipment.customer_email != user.email:
        raise HTTPException(status_code=403, detail="You do not have access to this shipment.")

    if shipment.status in ("Delivered", "Cancelled"):
        raise HTTPException(status_code=409, detail="This shipment can no longer be cancelled.")
    if not is_admin:
        if shipment.status not in CUSTOMER_CANCELLABLE:
            raise HTTPException(
                status_code=409,
                detail="This shipment has already left our custody — contact support to arrange cancellation.",
            )
        if shipment.paid:
            raise HTTPException(
                status_code=409,
                detail="This shipment is paid — cancellation and refund are handled by the DBZ team. Contact support.",
            )

    tracking_service.record_status_change(
        db,
        shipment,
        new_status="Cancelled",
        actor_email=user.email,
        actor_role=user.role,
        note=(payload or {}).get("reason") or "Cancelled at customer request.",
        action="shipment.cancel",
    )
    db.commit()
    db.refresh(shipment)
    return shipment
