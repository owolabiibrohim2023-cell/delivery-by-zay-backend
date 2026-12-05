"""Booking → payment gate → tracking lifecycle tests (the core workflow).

Verifies, over real HTTP:
  1. Public booking captures tracking_mode (BookingRead exposes it).
  2. Admin invoice against the booking auto-creates the shipment (paid=False).
  3. Tracking is PAYMENT-GATED (402) before a verified payment — both the
     public tracking endpoint and admin status updates.
  4. A signed Paystack webhook unlocks tracking and seeds the first milestone.
  5. Status changes record previous_status in history (camelCase admin route).
  6. Authorization + cancellation business rules are enforced.
"""

import hashlib
import hmac
import json
import os

import pytest
import sqlite3

SECRET = "sk_test_pytest_local"


def _sign(body: bytes) -> str:
    return hmac.new(SECRET.encode(), body, hashlib.sha512).hexdigest()


def _db():
    return sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))


@pytest.fixture(scope="session")
def invoiced_booking(client, admin_headers, booking):
    """Invoice the booking → payment-gated shipment auto-created (paid=False)."""
    r = client.post(
        "/api/payments",
        headers=admin_headers,
        json={
            "customer_email": booking["sender_email"],  # BookingRead is snake_case
            "booking_reference": booking["reference"],
            "description": "Air freight London",
            "amount": 185000,
        },
    )
    assert r.status_code == 201, r.text
    payment = r.json()
    assert payment["shipment_id"] is not None, "invoice must auto-create the shipment"
    return {"booking": booking, "payment": payment}


def test_booking_captures_tracking_mode(client, booking):
    assert booking["status"] == "Pending Review"
    assert booking["tracking_mode"] == "courier"


def test_booking_persists_submitted_fields(booking):
    with _db() as db:
        row = db.execute(
            "SELECT sender_name, sender_email, receiver_city, package_json, tracking_mode "
            "FROM bookings WHERE reference=?",
            (booking["reference"],),
        ).fetchone()

    assert row is not None
    sender_name, sender_email, receiver_city, package_json, tracking_mode = row
    assert sender_name == "Ada Obi"
    assert sender_email == "ada@example.com"
    assert receiver_city == "London"
    assert json.loads(package_json)["deliveryOption"] == "Door-to-door delivery"
    assert tracking_mode == "courier"


def test_booking_rejects_unsupported_tracking_mode(client):
    response = client.post(
        "/api/bookings",
        json={
            "sender": {
                "full_name": "Ada Obi",
                "email": "ada@example.com",
                "phone": "08100000001",
                "pickup_address": "1 Market Road",
                "state": "Lagos",
            },
            "receiver": {
                "full_name": "John Smith",
                "phone": "+447700000002",
                "address": "10 Down St",
                "city": "London",
                "country": "United Kingdom",
            },
            "pkg": {
                "type": "Box",
                "category": "Personal Effects",
                "description": "Sealed carton of books",
                "weight": 4.5,
                "dimensions": "40 x 35 x 30 cm",
                "method": "Air Freight",
                "deliveryOption": "Door-to-door delivery",
            },
            "tracking_mode": "unsupported",
        },
    )

    assert response.status_code == 422
    assert any(
        error["loc"] == ["body", "tracking_mode"]
        for error in response.json()["detail"]
    )


def test_invoice_auto_creates_gated_shipment(client, admin_headers, invoiced_booking):
    payment = invoiced_booking["payment"]
    assert payment["status"] == "Pending"

    with _db() as db:
        paid, mode = db.execute(
            "SELECT paid, tracking_mode FROM shipments WHERE id=?", (payment["shipment_id"],)
        ).fetchone()
    assert paid == 0  # payment-gated until verification
    assert mode == "courier"  # copied from the booking


def test_tracking_is_payment_gated(client, invoiced_booking):
    payment = invoiced_booking["payment"]
    with _db() as db:
        tn = db.execute(
            "SELECT tracking_number FROM shipments WHERE id=?", (payment["shipment_id"],)
        ).fetchone()[0]
    r = client.get(f"/api/shipments/track/{tn}")
    assert r.status_code == 402  # no active tracking before payment
    assert "Payment pending" in r.json()["detail"]


def test_admin_tracking_update_blocked_before_payment(client, admin_headers, invoiced_booking):
    sid = invoiced_booking["payment"]["shipment_id"]
    r = client.post(
        f"/api/admin/shipments/{sid}/tracking",
        json={"status": "Processing", "location": "Lagos"},
        headers=admin_headers,
    )
    assert r.status_code == 402


def test_signed_webhook_unlocks_tracking(client, admin_headers, invoiced_booking):
    payment = invoiced_booking["payment"]
    body = json.dumps(
        {
            "event": "charge.success",
            "data": {
                "reference": payment["reference"],
                "amount": 18500000,  # kobo — must match 185000 NGN
                "currency": "NGN",
                "gateway_response": "Approved",
                "paid_at": "2026-11-26T10:00:00Z",
            },
        }
    ).encode()
    r = client.post(
        "/api/payments/webhook",
        content=body,
        headers={"x-paystack-signature": _sign(body), "Content-Type": "application/json"},
    )
    assert r.status_code == 200

    with _db() as db:
        tn = db.execute(
            "SELECT tracking_number FROM shipments WHERE id=?", (payment["shipment_id"],)
        ).fetchone()[0]
    track = client.get(f"/api/shipments/track/{tn}")
    assert track.status_code == 200
    data = track.json()
    assert data["paid"] is True
    assert data["trackingMode"] == "courier"
    assert data["history"], "first milestone must be seeded on unlock"


def test_status_change_records_previous_status(client, admin_headers, invoiced_booking):
    sid = invoiced_booking["payment"]["shipment_id"]

    r = client.post(
        f"/api/admin/shipments/{sid}/tracking",
        json={"status": "Shipment Received", "location": "Ikeja warehouse", "estimatedDelivery": "2026-12-10"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "Shipment Received"
    last = data["history"][-1]
    assert last["previousStatus"] == "Booking Received"
    assert last["status"] == "Shipment Received"

    r2 = client.post(
        f"/api/admin/shipments/{sid}/tracking",
        json={"status": "In Transit", "location": "London", "note": "Arrived UK"},
        headers=admin_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["history"][-1]["previousStatus"] == "Shipment Received"

    # audit trail captured the transition + the invoice creation
    with _db() as db:
        actions = {row[0] for row in db.execute("SELECT action FROM audit_logs").fetchall()}
    assert "shipment.tracking_update" in actions
    assert "payment.invoice_create" in actions


def test_customer_cannot_update_or_cancel_foreign_shipment(client, customer_headers, invoiced_booking):
    """Only the owning customer (or an admin) may act on a shipment."""
    sid = invoiced_booking["payment"]["shipment_id"]

    r = client.post(
        f"/api/shipments/{sid}/tracking",
        json={"status": "Delivered"},
        headers=customer_headers,
    )
    assert r.status_code == 403  # not authorized to update

    r2 = client.post(f"/api/shipments/{sid}/cancel", json={"reason": "changed mind"}, headers=customer_headers)
    assert r2.status_code == 403  # not the customer's shipment


def test_customer_cannot_cancel_paid_shipment(client, admin_headers, customer_headers, invoiced_booking):
    """Business rule: paid shipments are cancelled by the DBZ team only."""
    sid = invoiced_booking["payment"]["shipment_id"]
    # make the shipment owned by the test customer, put it in an early status
    # (custody rule passes) and mark it paid — isolating the paid-cancellation rule
    with _db() as db:
        db.execute(
            "UPDATE shipments SET customer_email='suite-customer@example.com', paid=1, status='Processing' WHERE id=?",
            (sid,),
        )
        db.commit()

    r = client.post(f"/api/shipments/{sid}/cancel", json={"reason": "changed mind"}, headers=customer_headers)
    assert r.status_code == 409  # paid → support/admin must handle it
    assert "paid" in r.json()["detail"].lower()


def test_invalid_status_rejected(client, admin_headers, invoiced_booking):
    sid = invoiced_booking["payment"]["shipment_id"]
    r = client.post(
        f"/api/admin/shipments/{sid}/tracking",
        json={"status": "Made Up Status"},
        headers=admin_headers,
    )
    assert r.status_code == 422
