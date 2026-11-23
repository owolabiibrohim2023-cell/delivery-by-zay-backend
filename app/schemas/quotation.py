from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class QuotationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    email: EmailStr
    phone: str | None = None
    origin: str
    destination: str
    packageType: str | None = None
    weight: float | None = Field(default=None, gt=0)
    dimensions: str | None = None
    preference: str | None = None
    notes: str | None = None


class QuotationRead(BaseModel):
    id: int
    reference: str
    name: str
    email: EmailStr
    origin: str
    destination: str
    package_type: str | None = None
    weight_kg: float | None = None
    status: str
    response: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
