from datetime import date, datetime

from pydantic import AliasChoices, BaseModel, Field


class TrackingEventRead(BaseModel):
    status: str
    previous_status: str | None = None
    location: str | None = None
    note: str | None = None
    event_time: datetime

    model_config = {"from_attributes": True}


class ShipmentRead(BaseModel):
    id: int
    tracking_number: str
    customer_email: str
    origin_city: str
    origin_state: str | None = None
    origin_country: str
    dest_city: str
    dest_state: str | None = None
    dest_country: str
    method: str | None = None
    service: str | None = None
    weight_kg: float | None = None
    pieces: int
    description: str | None = None
    status: str
    carrier: str | None = None
    ship_date: date | None = None
    estimated_delivery: date | None = None
    tracking_events: list[TrackingEventRead] = []

    model_config = {"from_attributes": True}


class TrackingUpdate(BaseModel):
    """Admin tracking update. Accepts camelCase (frontend) and snake_case."""

    model_config = {"populate_by_name": True}

    status: str
    location: str | None = None
    note: str | None = None
    estimated_delivery: date | None = Field(
        default=None,
        validation_alias=AliasChoices("estimated_delivery", "estimatedDelivery"),
    )
    carrier: str | None = None


class AdminShipmentCreate(BaseModel):
    """Admin shipment creation (trusted server-side data). Accepts the
    camelCase payload the admin dashboard sends and snake_case."""

    model_config = {"populate_by_name": True}

    customer_name: str = Field(
        validation_alias=AliasChoices("customer_name", "customerName"),
    )
    customer_email: str = Field(
        validation_alias=AliasChoices("customer_email", "customerEmail"),
    )
    origin: dict
    destination: dict
    method: str | None = None
    service: str | None = None
    weight: float | None = Field(default=None, gt=0)
    pieces: int = Field(default=1, ge=1)
    description: str | None = None
    ship_date: date | None = Field(
        default=None, validation_alias=AliasChoices("ship_date", "shipDate")
    )
    estimated_delivery: date | None = Field(
        default=None, validation_alias=AliasChoices("estimated_delivery", "estimatedDelivery")
    )
    carrier: str | None = None
    status: str = "Booking Received"
    notes: str | None = None
    tracking_number: str | None = Field(
        default=None, validation_alias=AliasChoices("tracking_number", "trackingNumber")
    )
