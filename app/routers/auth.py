"""Authentication routes — JWT-based.

Implemented with the SQLAlchemy models so the platform has a real,
working auth foundation from day one. Registration/login return JWTs;
password hashing and all secret handling happen here (backend only).
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.user import ChangePassword, Token, UserCreate, UserLogin, UserRead, UserUpdate
from app.utils.audit import write_audit
from app.utils.security import (
    create_access_token,
    create_reset_token,
    decode_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])
bearer_scheme = HTTPBearer(auto_error=False)



def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db)
) -> User:

    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not credentials:
        raise credentials_error

    token = credentials.credentials

    payload = decode_token(token)

    if not payload or payload.get("type") != "access":
        raise credentials_error

    user = db.scalar(
        select(User).where(User.email == payload.get("sub"))
    )

    if not user or not user.is_active:
        raise credentials_error

    return user

def require_admin(user: User = Depends(get_current_user)) -> User:
    """
    Restrict access to administrators only.
    """
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required."
        )

    return user

@router.post("/register", response_model=Token, status_code=201)
def register(payload: UserCreate, db: Session = Depends(get_db)):
    """Create a new user account and return an access token."""
    existing_user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered.")

    hashed_password = hash_password(payload.password)
    new_user = User(
        email=payload.email.lower(),
        full_name=payload.full_name.strip(),
        hashed_password=hashed_password,
        role="customer",
        is_active=True,
        created_at=datetime.now(timezone.utc),
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    token = create_access_token(new_user.email, new_user.role)
    return Token(access_token=token, user=UserRead.model_validate(new_user))

@router.post("/login", response_model=Token)
def login(payload: UserLogin, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account is disabled.")

    token = create_access_token(user.email, user.role)
    return Token(access_token=token, user=UserRead.model_validate(user))


@router.get("/me", response_model=UserRead)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserRead)
def update_me(payload: UserUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Profile update — name, phone and (customers) city. Role/email/password
    are deliberately NOT editable here; password has its own endpoint."""
    updates = payload.model_dump(exclude_unset=True)
    if "full_name" in updates and updates["full_name"]:
        user.full_name = updates["full_name"].strip()
    if updates.get("phone") is not None:
        user.phone = updates["phone"].strip()
    if updates.get("city"):
        from app.models.customer import Customer

        profile = db.scalar(select(Customer).where(Customer.user_id == user.id))
        if profile is None:
            profile = Customer(user_id=user.id, city=updates["city"])
            db.add(profile)
        else:
            profile.city = updates["city"]

    write_audit(
        db,
        actor_email=user.email,
        actor_role=user.role,
        action="auth.profile_update",
        entity_type="user",
        entity_id=str(user.id),
        detail=", ".join(sorted(k for k in updates if updates[k] is not None)) or "profile",
    )
    db.commit()
    db.refresh(user)
    return user


@router.post("/change-password")
def change_password(payload: ChangePassword, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Change password — requires the CURRENT password (never a body-only reset)."""
    if not verify_password(payload.current_password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=422, detail="The new password must be different.")
    user.hashed_password = hash_password(payload.new_password)
    write_audit(
        db,
        actor_email=user.email,
        actor_role=user.role,
        action="auth.password_change",
        entity_type="user",
        entity_id=str(user.id),
    )
    db.commit()
    return {"detail": "Password updated."}


@router.post("/forgot-password")
def forgot_password(payload: dict, db: Session = Depends(get_db)):
    """Always returns 202 — never reveals whether the email exists."""
    email = (payload.get("email") or "").lower().strip()
    user = db.scalar(select(User).where(User.email == email)) if email else None
    if user:
        from app.services.email_service import send_templated  # local import to avoid cycles

        token = create_reset_token(email)
        send_templated("password_reset", email, {"name": user.full_name, "token": token})
    return {"detail": "If an account exists for this email, reset instructions have been sent."}


@router.post("/reset-password")
def reset_password(payload: dict, db: Session = Depends(get_db)):
    from app.utils.security import decode_token, hash_password

    token = payload.get("token") or ""
    password = payload.get("password") or ""
    decoded = decode_token(token)
    if not decoded or decoded.get("type") != "reset":
        raise HTTPException(status_code=400, detail="Invalid or expired reset token.")
    if len(password) < 8:
        raise HTTPException(status_code=422, detail="Password must be at least 8 characters.")

    user = db.scalar(select(User).where(User.email == decoded.get("sub")))
    if not user:
        raise HTTPException(status_code=404, detail="Account not found.")
    user.hashed_password = hash_password(password)
    db.commit()
    return {"detail": "Password updated. You can now sign in."}
