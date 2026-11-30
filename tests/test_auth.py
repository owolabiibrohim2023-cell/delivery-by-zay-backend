"""Authentication & RBAC tests."""


def test_register_creates_customer_role(client):
    r = client.post(
        "/api/auth/register",
        json={"full_name": "Role Check", "email": "roles@example.com", "password": "password-123"},
    )
    assert r.status_code == 201
    token = r.json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["role"] == "customer"  # role can NEVER be self-granted


def test_login_wrong_password_rejected(client):
    r = client.post(
        "/api/auth/login",
        json={"email": "suite-customer@example.com", "password": "wrong-password"},
    )
    assert r.status_code == 401


def test_me_requires_token(client):
    assert client.get("/api/auth/me").status_code in (401, 403)


def test_passwords_are_hashed(client):
    import sqlite3
    import os

    db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
    rows = db.execute("SELECT hashed_password FROM users LIMIT 3").fetchall()
    db.close()
    for (hashed,) in rows:
        assert not hashed.startswith("password")
        assert hashed.startswith("$2")  # bcrypt


def test_customer_cannot_access_admin_endpoints(client, customer_headers):
    assert client.get("/api/admin/stats", headers=customer_headers).status_code == 403
    assert client.get("/api/admin/shipments", headers=customer_headers).status_code == 403
    assert client.get("/api/admin/customers", headers=customer_headers).status_code == 403


def test_admin_can_access_admin_endpoints(client, admin_headers):
    r = client.get("/api/admin/stats", headers=admin_headers)
    assert r.status_code == 200
