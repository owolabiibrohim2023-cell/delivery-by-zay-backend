"""Shared pytest fixtures.

Every test run uses a THROWAWAY SQLite database (tmp file) so tests never
touch the dev database. Environment is configured BEFORE app modules are
imported so pydantic-settings picks it up.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_TMP_DB = os.path.join(tempfile.gettempdir(), "dbz_test.db")
if os.path.exists(_TMP_DB):
    os.remove(_TMP_DB)

os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DB}"
os.environ["ENV"] = "development"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-not-for-production"
# Paystack TEST-mode style key — server-side only, never used for real money
os.environ["PAYSTACK_SECRET_KEY"] = "sk_test_pytest_local"
os.environ["PAYMENTS_ENABLED"] = "true"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    """TestClient with startup events executed (tables created)."""
    with TestClient(app) as c:
        yield c


def _register_and_login(client: TestClient, email: str, password: str, promote_sql: bool = False):
    """Helper: register a customer account and return its auth headers."""
    import sqlite3

    r = client.post(
        "/api/auth/register",
        json={"full_name": "Test User", "email": email, "password": password, "phone": "08100000000"},
    )
    assert r.status_code == 201, r.text
    if promote_sql:
        db = sqlite3.connect(os.environ["DATABASE_URL"].replace("sqlite:///", ""))
        db.execute("UPDATE users SET role='admin' WHERE email=?", (email,))
        db.commit()
        db.close()
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def admin_headers(client):
    return _register_and_login(client, "suite-admin@example.com", "admin-password-1", promote_sql=True)


@pytest.fixture(scope="session")
def customer_headers(client):
    return _register_and_login(client, "suite-customer@example.com", "customer-password-1")


@pytest.fixture(scope="session")
def booking(client):
    """One real public booking used across shipment/payment tests."""
    payload = {
        "sender": {
            "full_name": "Ada Obi",
            "email": "ada@example.com",
            "phone": "08100000001",
            "pickup_address": "1 Market Road",
            "state": "Lagos",
            "country": "Nigeria",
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
            "quantity": 1,
            "dimensions": "40 x 35 x 30 cm",
            "method": "Air Freight",
            "deliveryOption": "Door-to-door delivery",
        },
        "tracking_mode": "courier",
    }
    r = client.post("/api/bookings", json=payload)
    assert r.status_code == 201, r.text
    return r.json()
