"""Payment model — Paystack transaction records.

Amounts always originate from this server-side record (created by an
administrator against a booking/invoice) — NEVER from frontend input.
Verification and webhooks update records only after server-side checks.

Statuses (exact set used across the platform):
  Pending    — created/awaiting payment (or checkout re-initialized)
  Successful — verified against Paystack (API verification or signed webhook)
  Failed     — Paystack reported failure
  Abandoned  — customer closed/left the Paystack checkout without paying
"""

from datetime import datetime

from sqlalchemy import DateTime, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

PAYMENT_STATUSES = ("Pending", "Successful", "Failed", "Abandoned")


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Internal D3Z reference (stable across retries), e.g. D3Z-PAY-4F7K2QX9
    reference: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    # Paystack transaction reference for the CURRENT checkout attempt
    # (a fresh one is generated on every initialization/retry)
    paystack_reference: Mapped[str | None] = mapped_column(String(120), index=True)

    booking_reference: Mapped[str | None] = mapped_column(String(40), index=True)
    shipment_id: Mapped[int | None] = mapped_column(index=True)
    user_email: Mapped[str] = mapped_column(String(255), index=True)

    description: Mapped[str | None] = mapped_column(String(500))

    # Trusted amount — major units (e.g. 185000.00 NGN). Sent to Paystack
    # in kobo (×100) during server-side initialization only.
    amount: Mapped[float] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(8), default="NGN")

    status: Mapped[str] = mapped_column(String(30), default="Pending", index=True)

    gateway_response: Mapped[str | None] = mapped_column(String(500))
    failed_reason: Mapped[str | None] = mapped_column(String(500))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
