"""Notifications routes."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.notification import Notification
from app.routers.auth import get_current_user, require_admin
from app.schemas.notification import NotificationRead, NotificationSend
from app.services.email_service import send_email

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("/mine", response_model=list[NotificationRead])
def my_notifications(db: Session = Depends(get_db), user=Depends(get_current_user)):
    stmt = select(Notification).where(
        (Notification.audience == "all") | (Notification.audience == user.email)
    )
    return list(db.scalars(stmt.order_by(Notification.created_at.desc())).unique())


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    notification = db.get(Notification, notification_id)
    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found.")
    if notification.audience not in ("all", user.email):
        raise HTTPException(status_code=403, detail="Not your notification.")
    notification.is_read = True
    db.commit()
    return {"detail": "Marked as read."}


@router.post("", status_code=201)
def send_notification(payload: NotificationSend, db: Session = Depends(get_db), admin=Depends(require_admin)):
    notification = Notification(
        audience=payload.audience,
        title=payload.title,
        body=payload.body,
        category=payload.category,
    )
    db.add(notification)
    db.commit()
    db.refresh(notification)

    delivered = False
    if notification.audience != "all":
        delivered = send_email(notification.audience, f"D3Z — {notification.title}", notification.body)
        if delivered:
            notification.email_sent = True
            db.commit()
    return {"detail": "Notification queued.", "email_delivered": delivered}
