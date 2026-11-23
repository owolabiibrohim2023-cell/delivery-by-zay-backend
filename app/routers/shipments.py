"""Shipments & tracking routes.

Preparation phase: endpoints are defined and typed so the frontend service
layer can connect without changes once the implementation is filled in.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.shipment import Shipment
from app.models.tracking_event import TrackingEvent
from app.routers.auth import get_current_user, require_admin
from app.schemas.shipment import ShipmentRead, TrackingUpdate

router = APIRouter(prefix="/shipments", tags=["shipments"])


@router.get("/track/{tracking_number}", response_model=ShipmentRead)
def track(tracking_number: str, db: Session = Depends(get_db)):
    """Public tracking by tracking number."""
    shipment = db.scalar(
        select(Shipment)
        .options(joinedload(Shipment.tracking_events))
        .where(Shipment.tracking_number == tracking_number.strip().upper())
    )
    if not shipment:
        raise HTTPException(status_code=404, detail="No shipment found for this tracking number.")
    return shipment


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
    """Admin: add a tracking event, update status / ETA / carrier."""
    shipment = db.scalar(
        select(Shipment).options(joinedload(Shipment.tracking_events)).where(Shipment.id == shipment_id)
    )
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found.")

    shipment.status = payload.status
    if payload.estimated_delivery:
        shipment.estimated_delivery = payload.estimated_delivery
    if payload.carrier:
        shipment.carrier = payload.carrier

    event = TrackingEvent(
        shipment_id=shipment.id,
        status=payload.status,
        location=payload.location,
        note=payload.note,
        created_by=admin.email,
    )
    db.add(event)
    db.commit()
    db.refresh(shipment)
    return shipment
