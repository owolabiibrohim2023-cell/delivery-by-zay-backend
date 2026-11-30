"""Payments routes — Paystack integration.

Flow:
  1. Admin creates a trusted payment record (invoice) server-side with the
     amount — POST /api/payments  (amount NEVER comes from the frontend).
  2. Customer lists their payments — GET /api/payments/mine.
  3. Customer clicks Pay Now → POST /api/payments/initialize (payment id
     only). The server validates the record, converts the TRUSTED amount to
     kobo, initializes with Paystack and returns the authorization URL.
  4. Customer is redirected to Paystack, pays, and Paystack redirects back
     to  {FRONTEND_URL}/dashboard/payments?reference=<paystack_reference>.
  5. The frontend calls GET /api/payments/verify/{reference} — the server
     re-verifies with Paystack, checks status + amount + currency against
     the stored record, and only then marks the payment Successful.
  6. Paystack also sends a webhook (POST /api/payments/webhook) which is
     accepted ONLY with a valid HMAC SHA512 signature; duplicates and
     unverified data can never update a record.
"""

import json
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.booking import Booking
from app.models.payment import Payment
from app.models.shipment import Shipment
from app.models.tracking_event import TrackingEvent
from app.routers.auth import get_current_user, require_admin
from app.schemas.payment import InitializeRequest, PaymentAdminCreate, PaymentRead
from app.services import payments_service
from app.utils.audit import write_audit
from app.utils.format_refs import generate_reference

logger = logging.getLogger("d3z.payments")

router = APIRouter(prefix="/payments", tags=["payments"])

# Statuses from which a checkout (re)initialization is allowed
INITIALIZABLE_STATUSES = {"Pending", "Failed", "Abandoned"}


def _get_payment_for_user(db: Session, payment_id: int, user) -> Payment:
    payment = db.get(Payment, payment_id)
    if not payment:
        raise HTTPException(status_code=404, detail="Payment record not found.")
    if user.role != "admin" and payment.user_email.lower() != user.email.lower():
        raise HTTPException(status_code=403, detail="You do not have access to this payment.")
    return payment


def _payment_by_reference(db: Session, reference: str) -> Payment | None:
    """Find a payment by its Paystack attempt reference, falling back to the
    internal D3Z reference."""
    payment = db.scalar(
        select(Payment).where(Payment.paystack_reference == reference)
    )
    if not payment:
        payment = db.scalar(select(Payment).where(Payment.reference == reference))
    return payment


def _create_shipment_for_booking(db: Session, booking: Booking) -> Shipment:
    """Create the shipment record for an approved/quoted booking so the
    payment record (and therefore tracking) is bound to something concrete.
    The shipment stays payment-gated (paid=False) until verification."""
    pkg = booking.package() or {}
    try:
        weight_kg = float(pkg.get("weight")) if pkg.get("weight") else None
    except (TypeError, ValueError):
        weight_kg = None

    shipment = Shipment(
        tracking_number=generate_reference("D3Z"),
        customer_email=booking.sender_email,
        origin_city=booking.sender_state or "Lagos",
        origin_state=None,
        origin_country="Nigeria",
        dest_city=booking.receiver_city or booking.receiver_state or booking.receiver_country or "—",
        dest_state=booking.receiver_state,
        dest_country=booking.receiver_country or "—",
        method=pkg.get("method"),
        service=pkg.get("deliveryOption"),
        weight_kg=weight_kg,
        pieces=int(pkg.get("quantity") or 1),
        description=pkg.get("description"),
        status="Booking Received",
        tracking_mode=(booking.tracking_mode or "in_transit"),
        paid=False,
    )
    db.add(shipment)
    db.flush()  # assign shipment.id
    booking.shipment_id = shipment.id
    return shipment


def _mark_successful(db: Session, payment: Payment, gateway_response: str, paid_at=None) -> None:
    """Mark a payment Successful (amount/currency already verified by the
    caller) and unlock active tracking on its shipment."""
    payment.status = "Successful"
    payment.gateway_response = gateway_response
    payment.failed_reason = None
    payment.paid_at = paid_at or datetime.now(timezone.utc)

    shipment = None
    if payment.shipment_id:
        shipment = db.get(Shipment, payment.shipment_id)
    if shipment is None and payment.booking_reference:
        booking = db.scalar(select(Booking).where(Booking.reference == payment.booking_reference))
        if booking:
            if booking.shipment_id:
                shipment = db.get(Shipment, booking.shipment_id)
            else:
                shipment = _create_shipment_for_booking(db, booking)
                payment.shipment_id = shipment.id

    if shipment is not None:
        shipment.paid = True
        shipment.payment_id = payment.id
        if not shipment.tracking_events:
            db.add(
                TrackingEvent(
                    shipment_id=shipment.id,
                    status="Booking Received",
                    location=f"{shipment.origin_city}, Nigeria",
                    note="Payment verified — active tracking unlocked.",
                    created_by="payments",
                )
            )
    db.flush()


# ---------------------------------------------------------------- customer


@router.get("/mine", response_model=list[PaymentRead])
def my_payments(db: Session = Depends(get_db), user=Depends(get_current_user)):
    """The authenticated customer's payments/invoices."""
    return list(
        db.scalars(
            select(Payment)
            .where(Payment.user_email == user.email)
            .order_by(Payment.created_at.desc(), Payment.id.desc())
        ).unique()
    )


@router.post("/initialize")
async def initialize(payload: InitializeRequest, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Initialize a Paystack checkout for a trusted payment record.

    The frontend supplies ONLY the payment id. The amount is taken from the
    database record and converted to kobo here — never from the request.
    """
    payments_service.require_active()

    payment = _get_payment_for_user(db, payload.payment_id, user)

    if payment.status == "Successful":
        raise HTTPException(status_code=409, detail="This payment has already been completed.")
    if payment.status not in INITIALIZABLE_STATUSES:
        raise HTTPException(status_code=409, detail="This payment cannot be initialized right now.")

    amount_minor = payments_service.to_kobo(payment.amount)  # NGN → kobo
    if amount_minor <= 0:
        raise HTTPException(status_code=422, detail="Payment record has an invalid amount.")

    # Fresh unique reference per checkout attempt (retries stay possible)
    paystack_reference = generate_reference("D3Z-T")
    callback_url = f"{settings.frontend_url.rstrip('/')}/dashboard/payments"

    try:
        result = await payments_service.initialize_transaction(
            email=user.email,
            amount_minor=amount_minor,
            currency=payment.currency or settings.paystack_currency,
            reference=paystack_reference,
            callback_url=callback_url,
        )
    except payments_service.PaymentsDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    # Persist the attempt so verification/webhooks can match it
    payment.paystack_reference = paystack_reference
    payment.status = "Pending"
    payment.failed_reason = None
    db.commit()

    return {
        "authorization_url": result["authorization_url"],
        "reference": paystack_reference,
        "amount": float(payment.amount),
        "currency": payment.currency,
        "redirect": True,
    }


@router.get("/verify/{reference}")
async def verify(reference: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Server-side verification after the customer returns from Paystack.

    Confirms status, amount (kobo) and currency with Paystack before any
    update. Idempotent: an already-Successful record is never re-updated.
    """
    payments_service.require_active()

    payment = _payment_by_reference(db, reference.strip())
    if not payment:
        raise HTTPException(status_code=404, detail="No payment found for this reference.")
    if user.role != "admin" and payment.user_email.lower() != user.email.lower():
        raise HTTPException(status_code=403, detail="You do not have access to this payment.")

    if payment.status == "Successful":
        return {
            "verified": True,
            "already_verified": True,
            "status": payment.status,
            "reference": payment.reference,
            "message": "This payment was already verified and marked successful.",
        }

    try:
        data = await payments_service.verify_transaction(reference)
    except payments_service.PaymentsDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    expected_minor = payments_service.to_kobo(payment.amount)

    if data["paystack_status"] == "success":
        # Trust nothing: amount AND currency must match the stored record.
        if data["amount_minor"] != expected_minor or (data["currency"] or payment.currency) != payment.currency:
            payment.failed_reason = (
                f"Verification mismatch — expected {expected_minor} minor units in {payment.currency}, "
                f"Paystack reported {data['amount_minor']} minor units in {data['currency']}. "
                "Payment NOT marked successful."
            )
            payment.gateway_response = data.get("gateway_response")
            db.commit()
            logger.error("Payment %s verification mismatch: %s", payment.reference, payment.failed_reason)
            return {
                "verified": False,
                "status": payment.status,
                "reference": payment.reference,
                "message": "Payment could not be verified — the amount did not match this invoice. "
                           "Contact support before retrying.",
            }

        _mark_successful(db, payment, data.get("gateway_response") or "Verified via Paystack API", data.get("paid_at"))
        db.commit()
        return {
            "verified": True,
            "already_verified": False,
            "status": payment.status,
            "reference": payment.reference,
            "message": "Payment successful — verified with Paystack. Active tracking is now unlocked.",
        }

    # Non-success outcomes update the status transparently (Failed/Abandoned/Pending)
    payment.status = data["d3z_status"]
    payment.gateway_response = data.get("gateway_response")
    db.commit()
    friendly = {
        "Failed": "The payment was declined or failed. You can retry from this page.",
        "Abandoned": "The checkout was closed before payment was completed. You can retry from this page.",
        "Pending": "The transaction is not complete yet. If you completed payment, check back shortly.",
    }
    return {
        "verified": False,
        "status": payment.status,
        "reference": payment.reference,
        "message": friendly.get(payment.status, "Payment is not complete."),
    }


# ------------------------------------------------------------------ webhook


@router.post("/webhook")
async def webhook(request: Request, db: Session = Depends(get_db)):
    """Paystack webhook — HMAC SHA512 signature REQUIRED.

    • Unsigned / wrongly-signed payloads are rejected with 401.
    • charge.success updates a record only when the amount and currency
      match the stored record, and never twice (duplicate events and
      already-successful records are ignored).
    • Always returns 200 for valid signatures so Paystack stops retrying.
    """
    raw_body = await request.body()
    signature = request.headers.get("x-paystack-signature")

    if not payments_service.verify_webhook_signature(raw_body, signature):
        logger.warning("Webhook rejected — invalid or missing signature.")
        raise HTTPException(status_code=401, detail="Invalid signature.")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")

    event = payload.get("event")
    data = payload.get("data") or {}
    reference = data.get("reference")

    if event in ("charge.success", "charge.failed") and reference:
        payment = _payment_by_reference(db, str(reference))
        if not payment:
            logger.info("Webhook for unknown reference %s — ignored.", reference)
            return {"detail": "Event received."}

        if event == "charge.success":
            if payment.status == "Successful":
                # Duplicate event — never double-update.
                return {"detail": "Event received (already processed)."}

            expected_minor = payments_service.to_kobo(payment.amount)
            event_amount = int(data.get("amount") or 0)
            event_currency = data.get("currency") or payment.currency
            if event_amount != expected_minor or event_currency != payment.currency:
                logger.error(
                    "Webhook amount/currency mismatch for %s (expected %s %s, got %s %s) — ignored.",
                    payment.reference, expected_minor, payment.currency, event_amount, event_currency,
                )
                payment.failed_reason = (
                    f"Webhook mismatch — expected {expected_minor} minor units in {payment.currency}, "
                    f"event reported {event_amount} minor units in {event_currency}."
                )
                db.commit()
                return {"detail": "Event received (amount mismatch — record unchanged)."}

            paid_at = data.get("paid_at")
            if paid_at:
                try:
                    paid_at = datetime.fromisoformat(str(paid_at).replace("Z", "+00:00"))
                except ValueError:
                    paid_at = datetime.now(timezone.utc)
            else:
                paid_at = datetime.now(timezone.utc)
            _mark_successful(db, payment, data.get("gateway_response") or "Verified via signed webhook", paid_at)
            db.commit()
            logger.info("Payment %s marked Successful via webhook — active tracking unlocked.", payment.reference)

        elif event == "charge.failed":
            if payment.status != "Successful":
                payment.status = "Failed"
                payment.gateway_response = data.get("gateway_response") or "charge.failed (webhook)"
                db.commit()

    return {"detail": "Event received."}


# -------------------------------------------------------------------- admin


@router.get("", response_model=list[PaymentRead])
def admin_list_payments(db: Session = Depends(get_db), admin=Depends(require_admin)):
    return list(
        db.scalars(select(Payment).order_by(Payment.created_at.desc(), Payment.id.desc())).unique()
    )


@router.post("", response_model=PaymentRead, status_code=201)
def admin_create_payment(
    payload: PaymentAdminCreate,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    """Create a trusted payment record (invoice) with a server-side amount.

    When a booking_reference is supplied and that booking has no shipment
    yet, the shipment record is created here (payment-gated, paid=False) so
    active tracking can be unlocked the moment this payment is verified.
    """
    payment = Payment(
        reference=generate_reference("D3Z-PAY"),
        user_email=payload.customer_email.lower(),
        booking_reference=(payload.booking_reference or None),
        description=payload.description,
        amount=payload.amount,
        currency=(payload.currency or "NGN").upper(),
        status="Pending",
    )

    booking = None
    if payment.booking_reference:
        booking = db.scalar(select(Booking).where(Booking.reference == payment.booking_reference))
        if booking and not booking.shipment_id:
            shipment = _create_shipment_for_booking(db, booking)
            payment.shipment_id = shipment.id

    db.add(payment)
    write_audit(
        db,
        actor_email=admin.email,
        actor_role="admin",
        action="payment.invoice_create",
        entity_type="payment",
        entity_id=payment.reference,
        detail=f"amount={payment.amount} {payment.currency} booking={payment.booking_reference or '-'}",
    )
    db.commit()
    db.refresh(payment)
    return payment
