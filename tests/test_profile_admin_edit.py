"""Finalization tests — profile update, password change, admin shipment edit."""


def test_patch_me_updates_profile(client, customer_headers):
    r = client.patch(
        "/api/auth/me",
        json={"name": "Renamed Customer", "phone": "08120000000", "city": "Lagos"},
        headers=customer_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["full_name"] == "Renamed Customer"
    assert body["phone"] == "08120000000"

    # city landed on the customer profile
    import os
    import sqlite3

    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    city = db.execute(
        "SELECT c.city FROM customers c JOIN users u ON u.id=c.user_id WHERE u.email=?",
        ("suite-customer@example.com",),
    ).fetchone()
    db.close()
    assert city and city[0] == "Lagos"

    # role/email can NOT be changed through this endpoint (ignored keys)
    r2 = client.patch(
        "/api/auth/me",
        json={"role": "admin", "email": "hacker@example.com"},
        headers=customer_headers,
    )
    assert r2.status_code == 200
    me = client.get("/api/auth/me", headers=customer_headers).json()
    assert me["role"] == "customer"
    assert me["email"] == "suite-customer@example.com"


def test_change_password_flow(client):
    r = client.post(
        "/api/auth/register",
        json={"full_name": "Pw Changer", "email": "pw@example.com", "password": "old-password-1"},
    )
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # wrong current password rejected
    bad = client.post(
        "/api/auth/change-password",
        json={"current_password": "wrong", "new_password": "new-password-9"},
        headers=headers,
    )
    assert bad.status_code == 401

    # same password rejected
    same = client.post(
        "/api/auth/change-password",
        json={"current_password": "old-password-1", "new_password": "old-password-1"},
        headers=headers,
    )
    assert same.status_code == 422

    ok = client.post(
        "/api/auth/change-password",
        json={"current_password": "old-password-1", "new_password": "new-password-9"},
        headers=headers,
    )
    assert ok.status_code == 200

    # old password no longer works, new one does
    assert client.post("/api/auth/login", json={"email": "pw@example.com", "password": "old-password-1"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "pw@example.com", "password": "new-password-9"}).status_code == 200


def test_admin_can_edit_shipment_details(client, admin_headers):
    # create a shipment then edit destination + weight (no status change)
    created = client.post(
        "/api/admin/shipments",
        json={
            "customerName": "Edit Target",
            "customerEmail": "edit@example.com",
            "origin": {"city": "Lagos", "country": "Nigeria"},
            "destination": {"city": "London", "country": "United Kingdom"},
            "weight": 5,
        },
        headers=admin_headers,
    )
    sid = created.json()["id"]

    r = client.patch(
        f"/api/admin/shipments/{sid}",
        json={"dest_city": "Manchester", "weight": 7.5, "carrier": "DHL"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["destination"]["city"] == "Manchester"
    assert data["weight"] == 7.5
    assert data["carrier"] == "DHL"
    assert data["status"] == "Booking Received"  # status untouched

    # audit recorded the edit
    import os
    import sqlite3

    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    rows = db.execute(
        "SELECT action, detail FROM audit_logs WHERE action='shipment.edit' AND entity_id=?",
        (str(sid),),
    ).fetchall()
    db.close()
    assert rows and "dest_city" in rows[0][1]


def test_customer_cannot_edit_shipments(client, customer_headers):
    r = client.patch("/api/admin/shipments/1", json={"dest_city": "X"}, headers=customer_headers)
    assert r.status_code == 403
