"""Shipment model — core freight record with tracking."""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

# Allowed shipment statuses (mirrors frontend dataset)
STATUSES = (
    "Booking Received",
    "Payment Pending",
    "Payment Confirmed",
    "Processing",
    "Shipment Received",
    "In Transit",
    "Customs Clearance",
    "Out for Delivery",
    "Delivered",
    "Cancelled",
    "On Hold",
)


class Shipment(Base):
    __tablename__ = "shipments"
    __table_args__ = (Index("ix_shipments_status_created", "status", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tracking_number: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)

    customer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    customer_email: Mapped[str] = mapped_column(String(255), index=True)

    # Origin
    origin_city: Mapped[str] = mapped_column(String(120))
    origin_state: Mapped[str | None] = mapped_column(String(120))
    origin_country: Mapped[str] = mapped_column(String(120), default="Nigeria")

    # Destination
    dest_city: Mapped[str] = mapped_column(String(120))
    dest_state: Mapped[str | None] = mapped_column(String(120))
    dest_country: Mapped[str] = mapped_column(String(120), index=True)

    # Cargo details
    method: Mapped[str | None] = mapped_column(String(40))          # Air Freight | Ocean Freight
    service: Mapped[str | None] = mapped_column(String(80))
    weight_kg: Mapped[float | None] = mapped_column(Numeric(10, 2))
    pieces: Mapped[int] = mapped_column(default=1)
    description: Mapped[str | None] = mapped_column(String(1000))

    # Lifecycle
    status: Mapped[str] = mapped_column(String(40), default="Booking Received", index=True)
    carrier: Mapped[str | None] = mapped_column(String(120))
    ship_date: Mapped[date | None] = mapped_column(Date)
    estimated_delivery: Mapped[date | None] = mapped_column(Date)
    delivered_at: Mapped[date | None] = mapped_column(Date)
    internal_notes: Mapped[str | None] = mapped_column(String(2000))

    # Payment gate — active tracking exists only after a verified payment.
    paid: Mapped[bool] = mapped_column(default=False, index=True)
    payment_id: Mapped[int | None] = mapped_column(index=True)
    # 'in_transit' (DBZ milestone tracking) or 'courier' (carrier portal)
    tracking_mode: Mapped[str] = mapped_column(String(20), default="in_transit", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    tracking_events: Mapped[list["TrackingEvent"]] = relationship(  # noqa: F821
        back_populates="shipment", cascade="all, delete-orphan", order_by="TrackingEvent.event_time"
    )
