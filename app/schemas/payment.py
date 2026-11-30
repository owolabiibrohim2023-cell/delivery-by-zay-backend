"""Pydantic schemas for the payments API."""

from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class InitializeRequest(BaseModel):
    """Frontend sends ONLY the payment id — never an amount."""

    payment_id: int = Field(gt=0)


class PaymentAdminCreate(BaseModel):
    """Administrator creates a trusted payment record (invoice) server-side."""

    customer_email: EmailStr
    booking_reference: str | None = None
    description: str | None = None
    amount: float = Field(gt=0, max_le=100_000_000)
    currency: str = Field(default="NGN", min_length=3, max_length=8)


class PaymentRead(BaseModel):
    id: int
    reference: str
    paystack_reference: str | None = None
    booking_reference: str | None = None
    shipment_id: int | None = None
    description: str | None = None
    user_email: str
    amount: float
    currency: str
    status: str
    gateway_response: str | None = None
    failed_reason: str | None = None
    paid_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
