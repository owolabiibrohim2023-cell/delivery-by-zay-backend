"""Quotation model — customer rate requests, answered by administrators.

No rates are auto-generated: quotations are human-confirmed before any
price is communicated.
"""

from datetime import datetime

from sqlalchemy import DateTime, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Quotation(Base):
    __tablename__ = "quotations"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)

    name: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(255), index=True)
    phone: Mapped[str | None] = mapped_column(String(50))
    origin: Mapped[str] = mapped_column(String(255))
    destination: Mapped[str] = mapped_column(String(255), index=True)
    package_type: Mapped[str | None] = mapped_column(String(80))
    weight_kg: Mapped[float | None] = mapped_column(Numeric(10, 2))
    dimensions: Mapped[str | None] = mapped_column(String(120))
    shipping_preference: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)

    status: Mapped[str] = mapped_column(String(30), default="New", index=True)  # New | Responded
    quoted_amount: Mapped[float | None] = mapped_column(Numeric(12, 2))
    quoted_currency: Mapped[str | None] = mapped_column(String(8))
    response: Mapped[str | None] = mapped_column(Text)
    responded_by: Mapped[str | None] = mapped_column(String(255))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
