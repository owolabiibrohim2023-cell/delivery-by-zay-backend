"""Email service — SMTP notifications (all credentials server-side only).

Notification types prepared:
  • Customer registration
  • Password reset
  • Booking confirmation / approval
  • Quotation response
  • Shipment status changes & dispatch
  • Successful delivery
"""

import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger("d3z.email")

BUSINESS_EMAIL = "deliveredbyzay@gmail.com"


def send_email(to: str, subject: str, body: str, reply_to: str | None = None) -> bool:
    """Send an email via SMTP. Returns True on success.

    In development (no SMTP configured) the message is logged instead of sent.
    """
    if not settings.smtp_host:
        logger.info("[dev-email] to=%s subject=%s\n%s", to, subject, body)
        return False

    msg = EmailMessage()
    msg["From"] = settings.email_from or BUSINESS_EMAIL
    msg["To"] = to
    msg["Subject"] = subject
    msg["Reply-To"] = reply_to or BUSINESS_EMAIL
    msg.set_content(body)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
            server.starttls()
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
        return True
    except Exception:  # noqa: BLE001 — email must never crash a request
        logger.exception("Email delivery failed")
        return False


def send_templated(template: str, to: str, context: dict) -> bool:
    """Simple template dispatcher for the prepared notification types."""
    subjects = {
        "registration": "Welcome to D3Z – Delivered by Zay",
        "password_reset": "Reset your D3Z password",
        "booking_confirmation": "Your D3Z booking has been received",
        "booking_approval": "Your D3Z booking has been approved",
        "quotation_response": "Your D3Z quotation is ready",
        "shipment_status": "Your D3Z shipment status changed",
        "shipment_dispatch": "Your D3Z shipment has been dispatched",
        "delivery": "Your D3Z shipment has been delivered",
    }
    subject = subjects.get(template, "D3Z notification")
    body = f"Hello {context.get('name', 'there')},\n\n{context.get('message', '')}\n\n— D3Z – Delivered by Zay\n{BUSINESS_EMAIL}"
    return send_email(to, subject, body)
