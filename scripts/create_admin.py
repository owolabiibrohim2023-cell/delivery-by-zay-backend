"""Bootstrap the initial administrator — SECURE creation path.

Registration always creates customers (role is never accepted from the
request body), so the first admin is created with this server-side script:

    cd backend
    python scripts/create_admin.py                     # reads ADMIN_EMAIL /
                                                       # ADMIN_PASSWORD from env
    python scripts/create_admin.py admin@example.com 'LongPassword123!'

If the account already exists it is promoted to the admin role (idempotent).
Run ONLY on trusted infrastructure — never expose this as an HTTP endpoint.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal  # noqa: E402
from app.models.user import User  # noqa: E402
from app.utils.security import hash_password  # noqa: E402
 # noqa: E402

def main() -> None:
    email = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("ADMIN_EMAIL", "")).strip().lower()
    password = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("ADMIN_PASSWORD", "")

    if not email or "@" not in email:
        print("Usage: python scripts/create_admin.py <email> <password>")
        print("       (or set ADMIN_EMAIL / ADMIN_PASSWORD env vars)")
        raise SystemExit(1)
    if len(password) < 8:
        print("ERROR: admin password must be at least 8 characters.")
        raise SystemExit(1)

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).one_or_none()
        if user:
            user.role = "admin"
            print(f"Existing account {email} promoted to admin role.")
        else:
            user = User(
                full_name=os.environ.get("ADMIN_NAME", "DBZ Administrator"),
                email=email,
                phone=os.environ.get("ADMIN_PHONE", None),
                hashed_password=hash_password(password),
                role="admin",
            )
            db.add(user)
            print(f"Admin account created: {email}")
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    main()
