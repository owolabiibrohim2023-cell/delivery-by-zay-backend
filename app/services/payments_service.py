"""Paystack payment service — ALL Paystack communication and secrets live
here (backend only).

Security model:
  • Initialization converts the TRUSTED database amount to kobo (×100) and
    calls Paystack — amounts supplied by the frontend are never trusted.
  • Verification always re-checks status, amount and currency against the
    stored record before anything is marked Successful.
  • Webhooks are accepted only when the HMAC SHA512 signature (computed with
    the server-side secret key) verifies against the raw request body.
  • Records are never updated from unverified webhook data, and duplicate
    events / duplicate verifications cannot double-update a record.

Payments stay disabled until PAYMENTS_ENABLED=true AND a secret key exist.
"""

import hashlib
import hmac
import logging
from datetime import datetime

import httpx

from app.config import settings

logger = logging.getLogger("d3z.payments")

PAYSTACK_INIT_URL = "https://api.paystack.co/transaction/initialize"
PAYSTACK_VERIFY_URL = "https://api.paystack.co/transaction/verify/"

# Map Paystack transaction statuses onto D3Z payment statuses.
PAYSTACK_STATUS_MAP = {
    "success": "Successful",
    "failed": "Failed",
    "abandoned": "Abandoned",
    # "ongoing" and anything unknown remain Pending
}


class PaymentsDisabledError(RuntimeError):
    """Raised when payments are not activated yet."""


def payments_active() -> bool:
    return bool(settings.payments_enabled and settings.paystack_secret_key)


def require_active() -> None:
    if not payments_active():
        raise PaymentsDisabledError(
            "Payments are not active — set PAYMENTS_ENABLED=true and PAYSTACK_SECRET_KEY "
            "on the server, then restart the API."
        )


def to_kobo(amount) -> int:
    """Convert a trusted Decimal/float major-unit amount to kobo (minor units)."""
    return int(round(float(amount) * 100))


def verify_webhook_signature(raw_body: bytes, signature: str | None) -> bool:
    """Verify the Paystack webhook signature: HMAC SHA512 of the RAW body
    using the server-side secret key, compared in constant time."""
    if not signature or not settings.paystack_secret_key:
        return False
    expected = hmac.new(
        settings.paystack_secret_key.encode("utf-8"),
        raw_body,
        digestmod=hashlib.sha512,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


async def initialize_transaction(
    email: str,
    amount_minor: int,
    currency: str,
    reference: str,
    callback_url: str | None = None,
) -> dict:
    """Initialize a Paystack transaction. amount_minor is in KOBO."""
    require_active()

    payload = {
        "email": email,
        "amount": amount_minor,  # kobo — converted from the trusted DB amount
        "currency": currency,
        "reference": reference,
    }
    if callback_url:
        payload["callback_url"] = callback_url

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                PAYSTACK_INIT_URL,
                json=payload,
                headers={
                    "Authorization": f"Bearer {settings.paystack_secret_key}",
                    "Content-Type": "application/json",
                },
            )
    except httpx.HTTPError as exc:
        logger.exception("Paystack initialize network error")
        raise RuntimeError("Could not reach Paystack. Please try again.") from exc

    data = resp.json() if resp.content else {}
    if resp.status_code >= 400 or not data.get("status"):
        message = (data.get("message") or f"Paystack rejected the transaction ({resp.status_code}).")
        logger.warning("Paystack initialize failed: %s", message)
        raise RuntimeError(message)

    authorization = data.get("data", {})
    return {
        "authorization_url": authorization.get("authorization_url"),
        "access_code": authorization.get("access_code"),
        "reference": reference,
        "amount_minor": amount_minor,
        "currency": currency,
    }


async def verify_transaction(reference: str) -> dict:
    """Verify a transaction directly with Paystack (server-to-server)."""
    require_active()

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{PAYSTACK_VERIFY_URL}{reference}",
                headers={"Authorization": f"Bearer {settings.paystack_secret_key}"},
            )
    except httpx.HTTPError as exc:
        logger.exception("Paystack verify network error")
        raise RuntimeError("Could not reach Paystack for verification.") from exc

    body = resp.json() if resp.content else {}
    if resp.status_code >= 400 or not body.get("status"):
        message = body.get("message") or f"Paystack verification failed ({resp.status_code})."
        logger.warning("Paystack verify failed: %s", message)
        raise RuntimeError(message)

    data = body.get("data", {}) or {}
    paid_at = None
    if data.get("paid_at"):
        try:
            paid_at = datetime.fromisoformat(str(data["paid_at"]).replace("Z", "+00:00"))
        except ValueError:
            paid_at = None

    return {
        "paystack_status": str(data.get("status") or "").lower(),
        "d3z_status": PAYSTACK_STATUS_MAP.get(
            str(data.get("status") or "").lower(), "Pending"
        ),
        "amount_minor": int(data.get("amount") or 0),
        "currency": data.get("currency"),
        "gateway_response": data.get("gateway_response"),
        "paid_at": paid_at,
    }
