"""Booking model — customer booking requests before shipment creation."""

from datetime import datetime
import json

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)

    user_id: Mapped[int | None] = mapped_column(index=True)

    # Sender
    sender_name: Mapped[str] = mapped_column(String(255))
    sender_email: Mapped[str] = mapped_column(String(255), index=True)
    sender_phone: Mapped[str] = mapped_column(String(50))
    sender_address: Mapped[str | None] = mapped_column(String(500))
    sender_state: Mapped[str | None] = mapped_column(String(120))
    sender_country: Mapped[str] = mapped_column(String(120), default="Nigeria")

    # Receiver
    receiver_name: Mapped[str] = mapped_column(String(255))
    receiver_email: Mapped[str | None] = mapped_column(String(255))
    receiver_phone: Mapped[str | None] = mapped_column(String(50))
    receiver_address: Mapped[str | None] = mapped_column(String(500))
    receiver_city: Mapped[str | None] = mapped_column(String(120))
    receiver_state: Mapped[str | None] = mapped_column(String(120))
    receiver_country: Mapped[str | None] = mapped_column(String(120), index=True)
    receiver_postal_code: Mapped[str | None] = mapped_column(String(20))

    # Package (stored as JSON blob: type, category, description, weight,
    # quantity, dimensions, method, delivery option, notes)
    package_json: Mapped[str] = mapped_column(Text, default="{}")

    # How the customer wants to follow this shipment:
    #   'in_transit' — DBZ milestone tracking (payment-gated)
    #   'courier'    — track on the carrier's own portal after handover
    tracking_mode: Mapped[str] = mapped_column(String(20), default="in_transit", index=True)

    status: Mapped[str] = mapped_column(String(30), default="Pending Review", index=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    shipment_id: Mapped[int | None] = mapped_column(index=True)  # set when approved & created

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def package(self) -> dict:
        try:
            return json.loads(self.package_json or "{}")
        except json.JSONDecodeError:
            return {}

    def set_package(self, data: dict) -> None:
        self.package_json = json.dumps(data, ensure_ascii=False)
