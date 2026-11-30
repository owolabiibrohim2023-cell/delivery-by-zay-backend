"""Tracking service — single source of truth for shipment status changes.

Every status change (admin update, admin create, payment unlock, cancel)
goes through record_status_change() so each transition is appended to the
shipment's tracking history with the previous status, actor and note, and
every change is written to the audit log.
"""

from datetime import date

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.shipment import Shipment
from app.models.tracking_event import TrackingEvent


def record_status_change(
    db: Session,
    shipment: Shipment,
    *,
    new_status: str,
    actor_email: str | None,
    actor_role: str | None,
    location: str | None = None,
    note: str | None = None,
    estimated_delivery: date | None = None,
    carrier: str | None = None,
    action: str = "shipment.tracking_update",
) -> Shipment:
    """Apply a validated status change to a shipment.

    The caller MUST have verified authorization and status validity where
    relevant; this helper records history + audit atomically (caller commits).
    """
    previous_status = shipment.status
    shipment.status = new_status
    if estimated_delivery:
        shipment.estimated_delivery = estimated_delivery
    if carrier:
        shipment.carrier = carrier
    if new_status == "Delivered" and shipment.delivered_at is None:
        shipment.delivered_at = date.today()

    db.add(
        TrackingEvent(
            shipment_id=shipment.id,
            status=new_status,
            previous_status=previous_status,
            location=location,
            note=note,
            created_by=actor_email,
        )
    )
    db.add(
        AuditLog(
            actor_email=actor_email,
            actor_role=actor_role,
            action=action,
            entity_type="shipment",
            entity_id=str(shipment.id),
            detail=f"{previous_status} → {new_status}" + (f" — {note}" if note else ""),
        )
    )
    return shipment
