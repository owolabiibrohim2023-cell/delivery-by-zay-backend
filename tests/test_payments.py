"""Payment tests — Paystack initialize/verify/webhook, idempotency, gating.

Paystack HTTP calls are faked at the service boundary (async, like the real
client). Amounts always come from the server-side payment record; nothing is
ever trusted from the "frontend" side of these tests.
"""

import hashlib
import hmac
import json

import pytest

from app.services import payments_service

SECRET = "sk_test_pytest_local"


def _sign(body: bytes) -> str:
    return hmac.new(SECRET.encode(), body, hashlib.sha512).hexdigest()


def _mk_invoice(client, admin_headers, email, amount=185000.0):
    r = client.post(
        "/api/payments",
        headers=admin_headers,
        json={"customer_email": email, "description": "test invoice", "amount": amount},
    )
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------ initialize


def test_initialize_happy_path(client, admin_headers, monkeypatch):
    async def fake_init(**kwargs):
        assert kwargs["amount_minor"] == 18500000  # kobo conversion server-side
        assert kwargs["currency"] == "NGN"
        return {"authorization_url": "https://checkout.paystack.com/fake", "reference": kwargs["reference"]}

    monkeypatch.setattr(payments_service, "initialize_transaction", fake_init)

    invoice = _mk_invoice(client, admin_headers, "pay-init@example.com")
    r = client.post("/api/payments/initialize", json={"payment_id": invoice["id"]}, headers=admin_headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["authorization_url"].startswith("https://")
    assert data["reference"].startswith("D3Z-T-")


def test_initialize_rejects_unknown_payment(client, admin_headers):
    r = client.post("/api/payments/initialize", json={"payment_id": 999999}, headers=admin_headers)
    assert r.status_code == 404


def test_initialize_rejects_completed_payment(client, admin_headers, monkeypatch):
    async def fake_init(**kwargs):
        return {"authorization_url": "https://checkout.paystack.com/x", "reference": kwargs["reference"]}

    async def fake_verify(reference):
        return {
            "paystack_status": "success",
            "amount_minor": 2500000,
            "currency": "NGN",
            "gateway_response": "Approved",
            "paid_at": None,
            "d3z_status": "Successful",
        }

    monkeypatch.setattr(payments_service, "initialize_transaction", fake_init)
    monkeypatch.setattr(payments_service, "verify_transaction", fake_verify)

    invoice = _mk_invoice(client, admin_headers, "pay-done@example.com", 25000)
    init = client.post("/api/payments/initialize", json={"payment_id": invoice["id"]}, headers=admin_headers)
    reference = init.json()["reference"]
    v = client.get(f"/api/payments/verify/{reference}", headers=admin_headers)
    assert v.json()["verified"] is True

    r = client.post("/api/payments/initialize", json={"payment_id": invoice["id"]}, headers=admin_headers)
    assert r.status_code == 409  # already completed


# ---------------------------------------------------------------- verify


def test_verify_amount_mismatch_never_succeeds(client, admin_headers, monkeypatch):
    async def fake_init(**kwargs):
        return {"authorization_url": "https://checkout.paystack.com/y", "reference": kwargs["reference"]}

    async def fake_verify(reference):
        # Paystack reports a DIFFERENT amount than the stored invoice
        return {
            "paystack_status": "success",
            "amount_minor": 100000,  # NGN 1,000 vs stored 185,000
            "currency": "NGN",
            "gateway_response": "Approved",
            "paid_at": None,
            "d3z_status": "Successful",
        }

    monkeypatch.setattr(payments_service, "initialize_transaction", fake_init)
    monkeypatch.setattr(payments_service, "verify_transaction", fake_verify)

    invoice = _mk_invoice(client, admin_headers, "pay-mismatch@example.com")
    init = client.post("/api/payments/initialize", json={"payment_id": invoice["id"]}, headers=admin_headers)
    reference = init.json()["reference"]
    v = client.get(f"/api/payments/verify/{reference}", headers=admin_headers)
    body = v.json()
    assert body["verified"] is False
    assert "did not match" in body["message"]

    import os
    import sqlite3

    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    status = db.execute("SELECT status FROM payments WHERE id=?", (invoice["id"],)).fetchone()[0]
    db.close()
    assert status != "Successful"  # record NEVER marked successful


def test_verify_failure_updates_status(client, admin_headers, monkeypatch):
    async def fake_init(**kwargs):
        return {"authorization_url": "https://checkout.paystack.com/z", "reference": kwargs["reference"]}

    async def fake_verify(reference):
        return {
            "paystack_status": "failed",
            "amount_minor": 0,
            "currency": "NGN",
            "gateway_response": "Declined by bank",
            "paid_at": None,
            "d3z_status": "Failed",
        }

    monkeypatch.setattr(payments_service, "initialize_transaction", fake_init)
    monkeypatch.setattr(payments_service, "verify_transaction", fake_verify)

    invoice = _mk_invoice(client, admin_headers, "pay-fail@example.com")
    init = client.post("/api/payments/initialize", json={"payment_id": invoice["id"]}, headers=admin_headers)
    reference = init.json()["reference"]
    v = client.get(f"/api/payments/verify/{reference}", headers=admin_headers)
    assert v.json()["verified"] is False
    assert v.json()["status"] == "Failed"


# --------------------------------------------------------------- webhook


def _mk_paid_webhook_payload(reference, amount=18500000):
    return json.dumps(
        {
            "event": "charge.success",
            "data": {
                "reference": reference,
                "amount": amount,
                "currency": "NGN",
                "gateway_response": "Approved",
                "paid_at": "2026-11-26T11:00:00Z",
            },
        }
    ).encode()


def test_webhook_requires_valid_signature(client):
    body = _mk_paid_webhook_payload("D3Z-T-DOESNOTEXIST")
    r = client.post(
        "/api/payments/webhook",
        content=body,
        headers={"x-paystack-signature": "bad-signature", "Content-Type": "application/json"},
    )
    assert r.status_code == 401
    r2 = client.post("/api/payments/webhook", content=body)
    assert r2.status_code == 401  # missing header


def test_webhook_unknown_reference_ignored(client):
    body = _mk_paid_webhook_payload("D3Z-T-UNKNOWNREF")
    r = client.post(
        "/api/payments/webhook",
        content=body,
        headers={"x-paystack-signature": _sign(body), "Content-Type": "application/json"},
    )
    assert r.status_code == 200  # accepted so Paystack stops retrying


def test_webhook_wrong_amount_ignored(client, admin_headers):
    invoice = _mk_invoice(client, admin_headers, "pay-webhook-amt@example.com")
    body = _mk_paid_webhook_payload(invoice["reference"], amount=999)  # wrong kobo
    r = client.post(
        "/api/payments/webhook",
        content=body,
        headers={"x-paystack-signature": _sign(body), "Content-Type": "application/json"},
    )
    assert r.status_code == 200
    assert "mismatch" in r.json()["detail"]

    import os
    import sqlite3

    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    status = db.execute("SELECT status FROM payments WHERE id=?", (invoice["id"],)).fetchone()[0]
    db.close()
    assert status != "Successful"


def test_webhook_success_marks_paid_and_is_idempotent(client, admin_headers):
    invoice = _mk_invoice(client, admin_headers, "pay-webhook-ok@example.com")
    body = _mk_paid_webhook_payload(invoice["reference"])
    headers = {"x-paystack-signature": _sign(body), "Content-Type": "application/json"}

    r1 = client.post("/api/payments/webhook", content=body, headers=headers)
    assert r1.status_code == 200

    import os
    import sqlite3
    from datetime import datetime

    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    row = db.execute("SELECT status, paid_at FROM payments WHERE id=?", (invoice["id"],)).fetchone()
    first_paid_at = row[1]
    db.close()
    assert row[0] == "Successful"

    # duplicate event must NOT double-process
    r2 = client.post("/api/payments/webhook", content=body, headers=headers)
    assert r2.status_code == 200
    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    row2 = db.execute("SELECT status, paid_at FROM payments WHERE id=?", (invoice["id"],)).fetchone()
    db.close()
    assert row2[0] == "Successful"
    assert row2[1] == first_paid_at  # unchanged — idempotent


def test_webhook_failed_event(client, admin_headers):
    invoice = _mk_invoice(client, admin_headers, "pay-webhook-fail@example.com")
    body = json.dumps(
        {"event": "charge.failed", "data": {"reference": invoice["reference"], "gateway_response": "Declined"}}
    ).encode()
    r = client.post(
        "/api/payments/webhook",
        content=body,
        headers={"x-paystack-signature": _sign(body), "Content-Type": "application/json"},
    )
    assert r.status_code == 200

    import os
    import sqlite3

    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    status = db.execute("SELECT status FROM payments WHERE id=?", (invoice["id"],)).fetchone()[0]
    db.close()
    assert status == "Failed"


# ------------------------------------------------- payments ↔ shipments


def test_payment_success_unlocks_booking_shipment(client, admin_headers, booking):
    """Full flow: booking → invoice → signed webhook → tracking unlocked."""
    payments = client.get("/api/payments", headers=admin_headers).json()
    payment = next(p for p in payments if p.get("booking_reference") == booking["reference"])
    if payment["status"] != "Successful":
        body = _mk_paid_webhook_payload(payment["reference"])
        client.post(
            "/api/payments/webhook",
            content=body,
            headers={"x-paystack-signature": _sign(body), "Content-Type": "application/json"},
        )

    import os
    import sqlite3

    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    tn = db.execute(
        "SELECT tracking_number FROM shipments WHERE id=?", (payment["shipment_id"],)
    ).fetchone()[0]
    db.close()

    track = client.get(f"/api/shipments/track/{tn}")
    assert track.status_code == 200
    assert track.json()["paid"] is True
