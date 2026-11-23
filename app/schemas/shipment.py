from datetime import date, datetime

from pydantic import BaseModel


class TrackingEventRead(BaseModel):
    status: str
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
    status: str
    location: str | None = None
    note: str | None = None
    estimated_delivery: date | None = None
    carrier: str | None = None
