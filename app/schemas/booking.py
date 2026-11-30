from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class SenderInfo(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    email: EmailStr
    phone: str
    pickup_address: str
    state: str
    country: str = "Nigeria"


class ReceiverInfo(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    email: EmailStr | None = None
    phone: str
    address: str
    city: str
    state: str | None = None
    country: str
    postal_code: str | None = None


class PackageInfo(BaseModel):
    type: str
    category: str
    description: str
    weight: float = Field(gt=0)
    quantity: int = Field(default=1, ge=1)
    dimensions: str
    method: str
    deliveryOption: str
    notes: str | None = None


class BookingCreate(BaseModel):
    sender: SenderInfo
    receiver: ReceiverInfo
    pkg: PackageInfo
    # 'in_transit' (DBZ milestone tracking, payment-gated) or 'courier'
    tracking_mode: str = Field(default="in_transit")


class BookingRead(BaseModel):
    id: int
    reference: str
    status: str
    tracking_mode: str
    shipment_id: int | None = None
    created_at: datetime
    sender_name: str
    sender_email: str
    receiver_city: str | None = None
    receiver_country: str | None = None

    model_config = {"from_attributes": True}
