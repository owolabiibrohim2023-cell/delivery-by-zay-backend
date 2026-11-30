import pytest
"""Admin dashboard endpoint tests — lists, aliases, search, stats, RBAC."""


def test_admin_shipments_list_shape(client, admin_headers):
    # ensure at least one shipment exists (self-sufficient test)
    client.post(
        "/api/admin/shipments",
        json={
            "customerName": "Shape Test",
            "customerEmail": "shape@example.com",
            "origin": {"city": "Lagos", "country": "Nigeria"},
            "destination": {"city": "London", "country": "United Kingdom"},
            "description": "Shape check",
        },
        headers=admin_headers,
    )
    r = client.get("/api/admin/shipments", headers=admin_headers)
    assert r.status_code == 200
    rows = r.json()
    assert isinstance(rows, list)
    assert rows, "at least one shipment exists"
    row = rows[0]
    for key in ("trackingNumber", "customerEmail", "origin", "destination", "status", "paid", "trackingMode", "history"):
        assert key in row


def test_admin_shipments_search_and_filter(client, admin_headers):
    r = client.get("/api/admin/shipments", params={"q": "London"}, headers=admin_headers)
    assert r.status_code == 200
    for row in r.json():
        assert "London" in (row["destination"]["city"] + row["destination"]["country"]) or row["destination"]["city"] == "London"

    r2 = client.get("/api/admin/shipments", params={"status": "Delivered"}, headers=admin_headers)
    assert r2.status_code == 200
    assert all(row["status"] == "Delivered" for row in r2.json())

    r3 = client.get("/api/admin/shipments", params={"page": 2, "limit": 1}, headers=admin_headers)
    assert r3.status_code == 200
    assert isinstance(r3.json(), list)


def test_admin_create_shipment_generates_tracking_number(client, admin_headers):
    payload = {
        "customerName": "Ngozi Test",
        "customerEmail": "ngozi@example.com",
        "origin": {"city": "Lagos", "state": "Lagos", "country": "Nigeria"},
        "destination": {"city": "Houston", "state": "TX", "country": "United States"},
        "method": "Sea Freight",
        "service": "Door-to-door delivery",
        "weight": 22.5,
        "pieces": 2,
        "description": "Two cartons of household goods",
    }
    r = client.post("/api/admin/shipments", json=payload, headers=admin_headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["trackingNumber"].startswith("D3Z-")
    assert data["status"] == "Booking Received"
    assert data["history"], "creation must write the first tracking event"
    assert data["paid"] is False


def test_admin_create_shipment_rejects_duplicate_tracking_number(client, admin_headers):
    # create one shipment, then try to reuse its tracking number
    first = client.post(
        "/api/admin/shipments",
        json={
            "customerName": "Dupe A",
            "customerEmail": "dupe-a@example.com",
            "origin": {"city": "Lagos", "country": "Nigeria"},
            "destination": {"city": "London", "country": "United Kingdom"},
        },
        headers=admin_headers,
    )
    assert first.status_code == 200
    number = first.json()["trackingNumber"]

    r = client.post(
        "/api/admin/shipments",
        json={
            "customerName": "Dupe B",
            "customerEmail": "dupe-b@example.com",
            "origin": {"city": "Lagos", "country": "Nigeria"},
            "destination": {"city": "London", "country": "United Kingdom"},
            "trackingNumber": number,
        },
        headers=admin_headers,
    )
    assert r.status_code == 409


def test_admin_customers_list(client, admin_headers, customer_headers):
    r = client.get("/api/admin/customers", headers=admin_headers)
    assert r.status_code == 200
    rows = r.json()
    assert rows, "registered customers exist"
    row = rows[0]
    for key in ("name", "email", "role", "shipments"):
        assert key in row
    assert all(row["role"] == "customer" for row in rows)  # admins are never listed as customers

    r2 = client.get("/api/admin/customers", params={"q": "suite-customer"}, headers=admin_headers)
    assert r2.status_code == 200
    assert any("suite-customer@example.com" == row["email"] for row in r2.json())


def test_admin_stats_shape(client, admin_headers, customer_headers):
    r = client.get("/api/admin/stats", headers=admin_headers)
    assert r.status_code == 200
    stats = r.json()
    assert stats["customers"] >= 1
    assert stats["shipments"]["total"] >= 1
    assert stats["bookings"]["approved"] >= 0
    assert stats["payments"]["successful"] >= 0
    assert "amountSuccessful" in stats["payments"]


def test_admin_bookings_alias_and_status(client, admin_headers, booking):
    r = client.get("/api/admin/bookings", headers=admin_headers)
    assert r.status_code == 200
    rows = r.json()
    match = next(b for b in rows if b["reference"] == booking["reference"])
    assert match["sender"]["fullName"] == "Ada Obi"
    assert match["pkg"]["method"] == "Air Freight"

    r2 = client.post(
        f"/api/admin/bookings/{match['id']}/status",
        json={"status": "Approved", "rejection_reason": ""},
        headers=admin_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "Approved"


def test_admin_quotes_alias(client, admin_headers):
    # create a quote first
    r = client.post(
        "/api/quotes",
        json={
            "name": "Quote Test",
            "email": "quote@example.com",
            "origin": "Abuja, Nigeria",
            "destination": "United Kingdom",
            "weight": 9.5,
        },
    )
    assert r.status_code == 201
    ref = r.json()["reference"]

    listing = client.get("/api/admin/quotes", headers=admin_headers)
    assert listing.status_code == 200
    row = next(q for q in listing.json() if q["reference"] == ref)
    assert row["status"] == "New"
    assert row["weight"] == 9.5  # camelCase mapping works

    respond = client.post(
        f"/api/admin/quotes/{row['id']}/respond",
        json={"message": "Your rate is ready."},
        headers=admin_headers,
    )
    assert respond.status_code == 200
    assert respond.json()["status"] == "Responded"


def test_admin_notifications_alias(client, admin_headers):
    r = client.post(
        "/api/admin/notifications",
        json={"audience": "all", "title": "Service update", "body": "New drop-off hours."},
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text


def test_audit_log_records_admin_actions(client, admin_headers):
    import os
    import sqlite3

    # actions written earlier in this file by real admin calls:
    # shipment.create, booking.approved, quote.respond
    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    actions = [r[0] for r in db.execute("SELECT action FROM audit_logs").fetchall()]
    db.close()
    assert "shipment.create" in actions
    assert "booking.approved" in actions
    assert "quote.respond" in actions
